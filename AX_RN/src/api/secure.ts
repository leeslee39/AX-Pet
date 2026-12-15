import { gcm } from '@noble/ciphers/aes';
import * as ExpoCrypto from 'expo-crypto';
import forge from 'node-forge';

import { API_BASE_URL } from './config';
import { SERVER_KEY_ID, SERVER_PUBLIC_KEY_PEM } from './serverKey';

// 앱 ↔ 서버 암호화 터널 (HTTPS 대신). 규격은 서버 app/crypto/tunnel.py 와 같다.
//
// 모든 API 요청을 봉투 하나에 담아 POST /api/x 로 보낸다. 봉투 안에 원래 주소(사용자 id)·헤더(인증 토큰)·본문이
// 들어 있어 밖에서는 보이지 않는다. 요청마다 새 AES-256 키를 만들고, 그 키는 서버 공개키(RSA-3072-OAEP)로 감싼다.
// 응답은 같은 키로 조각마다 암호화돼 온다 — 상담 채팅처럼 흘러나오는 응답도 조각이 오는 대로 푼다.

export const TUNNEL_PATH = '/api/x';
const IV_REQ = new Uint8Array(12);
const FRAME_HEAD = 0;
const FRAME_BODY = 1;
const FRAME_END = 2;

export const encryptionEnabled = () => SERVER_KEY_ID !== '' && SERVER_PUBLIC_KEY_PEM !== '';

// ── 바이트 변환 (Hermes 에 TextDecoder 가 없을 수 있어 forge 로 한다) ──
const utf8Bytes = (s: string): Uint8Array => binToBytes(forge.util.encodeUtf8(s));
const bytesToUtf8 = (b: Uint8Array): string => forge.util.decodeUtf8(bytesToBin(b));
const binToBytes = (bin: string): Uint8Array => {
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
};
const bytesToBin = (b: Uint8Array): string => {
  let s = '';
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return s;
};
const b64 = (b: Uint8Array) => forge.util.encode64(bytesToBin(b));
const unb64 = (s: string) => binToBytes(forge.util.decode64(s));
const ascii = (s: string) => utf8Bytes(s);

const reqAad = (kid: string) => ascii(`ax-tunnel/1 req ${kid}`);
const resAad = (kid: string, i: number) => ascii(`ax-tunnel/1 res ${kid} ${i}`);
const resIv = (i: number) => {
  const iv = new Uint8Array(12);
  iv[0] = 1;
  let n = i;
  for (let k = 11; k >= 1 && n > 0; k--) {
    iv[k] = n & 0xff;
    n = Math.floor(n / 256);
  }
  return iv;
};

let pubKey: forge.pki.rsa.PublicKey | null = null;
const publicKey = () => (pubKey ??= forge.pki.publicKeyFromPem(SERVER_PUBLIC_KEY_PEM) as forge.pki.rsa.PublicKey);

// forge 에는 있지만 타입 정의에 빠진 OAEP 인코더
type Pkcs1 = {
  encode_rsa_oaep: (key: forge.pki.rsa.PublicKey, message: string,
    options: { md: forge.md.MessageDigest; mgf1: { md: forge.md.MessageDigest }; seed: string }) => string;
};
const pkcs1 = (forge as unknown as { pkcs1: Pkcs1 }).pkcs1;

// RSA-OAEP(SHA-256). forge 의 난수(Math.random 일 수 있다) 대신 기기 난수로 seed 를 직접 준다.
const rsaOaepEncrypt = (data: Uint8Array): Uint8Array => {
  const key = publicKey();
  const md = forge.md.sha256.create();
  const encoded = pkcs1.encode_rsa_oaep(key, bytesToBin(data), {
    md,
    mgf1: { md: forge.md.sha256.create() },
    seed: bytesToBin(ExpoCrypto.getRandomBytes(32)),
  });
  return binToBytes(key.encrypt(encoded, 'RAW'));
};

export type UploadFile = { field: string; name: string; type: string; b64: string };

type Inner = {
  m: string;
  p: string;
  h: Record<string, string>;
  b: string | null;
  f: UploadFile[] | null;
  ts: number;
  n: string;
};

export type Sealed = { envelope: string; open: (frameLine: string, index: number) => { kind: number; data: Uint8Array } };

// 요청 하나를 봉투로 — 응답 조각을 풀 수 있는 함수도 함께 돌려준다 (키는 이 요청에만 쓴다)
export const seal = (method: string, path: string, headers: Record<string, string>, body: string | null,
  files: UploadFile[] | null = null): Sealed => {
  const key = ExpoCrypto.getRandomBytes(32);
  const inner: Inner = {
    m: method,
    p: path,
    h: Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v])),
    b: body === null ? null : b64(utf8Bytes(body)),
    f: files,
    ts: Date.now(),
    n: b64(ExpoCrypto.getRandomBytes(18)).replace(/[^A-Za-z0-9]/g, 'x'),
  };
  const ct = gcm(key, IV_REQ, reqAad(SERVER_KEY_ID)).encrypt(utf8Bytes(JSON.stringify(inner)));
  const envelope = JSON.stringify({ v: 1, kid: SERVER_KEY_ID, ek: b64(rsaOaepEncrypt(key)), ct: b64(ct) });
  const open = (line: string, i: number) => {
    const pt = gcm(key, resIv(i), resAad(SERVER_KEY_ID, i)).decrypt(unb64(line));
    return { kind: pt[0], data: pt.subarray(1) };
  };
  return { envelope, open };
};

// 응답 조각들을 차례로 푼다. 머리(상태코드)·본문 조각·끝을 알려 준다.
export class FrameReader {
  private i = 0;
  private buf = '';
  status = 0;
  contentType = '';
  ended = false;
  constructor(private sealed: Sealed, private onBody: (text: string) => void) {}

  // 지금까지 받은 응답 텍스트 중 새로 온 부분을 넣는다
  push(chunk: string) {
    this.buf += chunk;
    const lines = this.buf.split('\n');
    this.buf = lines.pop() ?? '';
    for (const line of lines) {
      if (!line) continue;
      const { kind, data } = this.sealed.open(line, this.i++);
      if (kind === FRAME_HEAD) {
        const head = JSON.parse(bytesToUtf8(data)) as { s: number; h: { 'content-type'?: string } };
        this.status = head.s;
        this.contentType = head.h['content-type'] ?? '';
      } else if (kind === FRAME_BODY) {
        this.onBody(bytesToUtf8(data));
      } else if (kind === FRAME_END) {
        this.ended = true;
      }
    }
  }
}

// 봉투를 열기 전 서버가 거절하면 평문 JSON {"detail"} 이 온다
const tunnelError = async (res: Response) => {
  let detail = `암호화 통신 실패 (${res.status})`;
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) detail = body.detail;
  } catch {
    // 본문 없음
  }
  return new Error(detail);
};

// fetch 와 같은 모양 — 응답을 다 받아 Response 로 돌려준다
export const secureFetch = async (path: string, init: RequestInit = {}, files: UploadFile[] | null = null): Promise<Response> => {
  const headers = { ...((init.headers as Record<string, string> | undefined) ?? {}) };
  const body = typeof init.body === 'string' ? init.body : null;
  const sealed = seal((init.method ?? 'GET').toUpperCase(), path, headers, body, files);
  const res = await fetch(`${API_BASE_URL}${TUNNEL_PATH}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: sealed.envelope,
  });
  if (res.headers.get('x-ax-tunnel') !== '1') throw await tunnelError(res);
  let text = '';
  const reader = new FrameReader(sealed, (t) => (text += t));
  reader.push((await res.text()) + '\n');
  if (!reader.ended) throw new Error('응답이 중간에 끊겼어요. 다시 시도해 주세요.');
  const empty = reader.status === 204 || reader.status === 304;
  return new Response(empty ? null : text, {
    status: reader.status,
    headers: reader.contentType ? { 'content-type': reader.contentType } : {},
  });
};

// 흘러나오는 응답(상담 채팅) — XHR 로 받으며 조각이 오는 대로 풀어 onText 로 넘긴다
export const secureStream = (
  path: string,
  method: string,
  headers: Record<string, string>,
  body: string | null,
  handlers: { onText: (t: string) => void; onDone: () => void; onError: (e: Error) => void },
  timeoutMs: number,
): XMLHttpRequest => {
  const sealed = seal(method, path, headers, body);
  const xhr = new XMLHttpRequest();
  const reader = new FrameReader(sealed, handlers.onText);
  let seen = 0;
  const feed = () => {
    const chunk = xhr.responseText.slice(seen);
    seen = xhr.responseText.length;
    if (chunk) reader.push(chunk);
  };
  xhr.open('POST', `${API_BASE_URL}${TUNNEL_PATH}`);
  xhr.setRequestHeader('Content-Type', 'application/json');
  xhr.timeout = timeoutMs;
  xhr.onprogress = () => {
    if (xhr.getResponseHeader('x-ax-tunnel') !== '1') return;   // 거절 응답은 다 받은 뒤 처리
    try {
      feed();
    } catch (e) {
      xhr.abort();
      handlers.onError(e instanceof Error ? e : new Error('응답을 풀 수 없어요'));
    }
  };
  xhr.onload = () => {
    if (xhr.getResponseHeader('x-ax-tunnel') !== '1') {
      let detail = `암호화 통신 실패 (${xhr.status})`;
      try {
        detail = (JSON.parse(xhr.responseText) as { detail?: string }).detail ?? detail;
      } catch {
        // 본문 없음
      }
      handlers.onError(new Error(detail));
      return;
    }
    try {
      feed();
      reader.push('\n');
      if (!reader.ended) throw new Error('응답이 중간에 끊겼어요. 다시 시도해 주세요.');
      handlers.onDone();
    } catch (e) {
      handlers.onError(e instanceof Error ? e : new Error('응답을 풀 수 없어요'));
    }
  };
  xhr.onerror = () => handlers.onError(new Error('서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해주세요.'));
  xhr.ontimeout = () => handlers.onError(new Error('요청 시간이 초과되었습니다.'));
  xhr.send(sealed.envelope);
  return xhr;
};

// 휴대폰 안의 파일(사진)을 base64 로 — 암호화 봉투에 넣어 보낸다
export const fileToBase64 = async (uri: string): Promise<string> => {
  const blob = await (await fetch(uri)).blob();
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error('사진을 읽지 못했어요'));
    r.readAsDataURL(blob);
  });
  return dataUrl.slice(dataUrl.indexOf(',') + 1);
};
