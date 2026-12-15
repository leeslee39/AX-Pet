"""앱 ↔ 서버 암호화 터널 (HTTPS 대신).

앱은 모든 API 요청을 암호화한 봉투 하나에 담아 POST /api/x 로 보낸다. 봉투 안에 원래 주소(사용자 id 포함)·
헤더(인증 토큰 포함)·본문이 들어 있어서, 밖에서는 '누가 무엇을 보냈는지'가 보이지 않는다.
서버는 봉투를 열어 원래 요청처럼 처리하고, 응답도 같은 키로 암호화해 돌려준다. 상담 채팅처럼 흘러나오는(스트리밍)
응답은 조각마다 암호화해 바로 보낸다.

규격 (ax-tunnel/1)
  요청  POST /api/x   Content-Type: application/json
        {"v": 1, "kid": KID, "ek": B64(RSA-OAEP-SHA256(K)), "ct": B64(AES-256-GCM(K, IV0, 안쪽, AAD))}
        K    = 요청마다 새로 만든 32바이트 AES 키 (재사용 금지)
        IV0  = 0x00 * 12            — 키가 요청마다 새것이라 고정 IV 로 충분하다
        AAD  = "ax-tunnel/1 req " + KID
        안쪽 = JSON {"m": 메서드, "p": 경로?쿼리, "h": {헤더(소문자)}, "b": B64(본문) | null,
                     "f": [{"field", "name", "type", "b64"}] | null,   ← 파일 올리기 (서버가 multipart 로 다시 만든다)
                     "ts": 보낸 시각(ms), "n": 일회용 번호(16바이트 hex)}
  응답  200 text/plain — 줄마다 조각 하나: B64(AES-256-GCM(K, IVi, [종류 1바이트] + 내용, AAD))
        IVi  = 0x01 + i (11바이트 빅엔디언)   i = 0, 1, 2 …
        AAD  = "ax-tunnel/1 res " + KID + " " + i
        종류 = 0x00 머리 JSON {"s": 상태코드, "h": {"content-type": …}} · 0x01 본문 조각 · 0x02 끝
        끝 조각이 없으면 중간에 잘린 응답이다 — 앱은 오류로 본다.
  봉투를 열기 전에 실패하면(형식·키·재전송) 평문 JSON 오류 {"detail": …} 를 400/401/409/503 으로 준다.

재전송 막기: ts 가 서버 시각과 5분 넘게 다르거나, 이미 본 n 이면 거절한다.
암호화 방식: settings.api_encryption — off(터널 끔) | optional(암호화·평문 둘 다 받음) | required(평문 API 거절).
평문으로 둘 것: 광고 사진(앱의 이미지 로더가 직접 받는다, 공개 정보) · 서버 공개키 · /health.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import secrets
import threading
import time
from urllib.parse import unquote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings
from app.crypto.keys import kid_of, load_private_key, public_pem

log = logging.getLogger("tunnel")

TUNNEL_PATH = "/api/x"
KEY_PATH = "/api/crypto/key"
VERSION = 1
MAX_SKEW_S = 300
MAX_ENVELOPE_BYTES = 25 * 1024 * 1024      # 사진 올리기 (base64 로 커진 것까지)
IV_REQ = b"\x00" * 12
FRAME_HEAD, FRAME_BODY, FRAME_END = 0, 1, 2
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
# 평문으로 받는 API (공개 정보)
_PUBLIC = [("GET", re.compile(r"^/api/game/sponsored/\d+/photo$")), ("GET", re.compile(f"^{KEY_PATH}$"))]
_OAEP = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


class TunnelError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def req_aad(kid: str) -> bytes:
    return f"ax-tunnel/1 req {kid}".encode()


def res_aad(kid: str, i: int) -> bytes:
    return f"ax-tunnel/1 res {kid} {i}".encode()


def res_iv(i: int) -> bytes:
    return b"\x01" + i.to_bytes(11, "big")


# ── 재전송 막기 ───────────────────────────────────────────────────────────────
class _NonceCache:
    def __init__(self):
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def check_and_add(self, nonce: str, now: float) -> bool:
        """처음 보는 번호면 기록하고 True."""
        with self._lock:
            if len(self._seen) > 50_000:
                self._seen = {n: t for n, t in self._seen.items() if t > now}
            if self._seen.get(nonce, 0) > now:
                return False
            self._seen[nonce] = now + 2 * MAX_SKEW_S
            return True


_nonces = _NonceCache()


# ── 봉투 열기 ─────────────────────────────────────────────────────────────────
def _private_key():
    try:
        return load_private_key(settings.api_rsa_key_path)
    except FileNotFoundError:
        raise TunnelError(503, "서버 암호화 키가 없어요")


def server_kid() -> str:
    return kid_of(_private_key().public_key())


def open_envelope(raw: bytes, now: float | None = None) -> tuple[bytes, str, dict]:
    """봉투를 열어 (AES 키, kid, 안쪽 요청) 을 돌려준다."""
    now = time.time() if now is None else now
    try:
        env = json.loads(raw)
        if env.get("v") != VERSION:
            raise TunnelError(400, "모르는 암호화 버전이에요")
        kid, ek, ct = env["kid"], base64.b64decode(env["ek"]), base64.b64decode(env["ct"])
    except TunnelError:
        raise
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise TunnelError(400, "암호화 봉투 형식이 잘못됐어요")
    key = _private_key()
    if kid != kid_of(key.public_key()):
        raise TunnelError(401, "서버 키가 바뀌었어요. 앱을 업데이트해 주세요")
    try:
        aes = key.decrypt(ek, _OAEP)
        if len(aes) != 32:
            raise ValueError
        inner = json.loads(AESGCM(aes).decrypt(IV_REQ, ct, req_aad(kid)))
    except (ValueError, InvalidTag):
        raise TunnelError(401, "암호를 풀 수 없어요")
    ts, nonce = inner.get("ts"), inner.get("n")
    if not isinstance(ts, (int, float)) or abs(now - ts / 1000) > MAX_SKEW_S:
        raise TunnelError(401, "요청 시각이 맞지 않아요. 휴대폰 시계를 확인해 주세요")
    if not isinstance(nonce, str) or not 16 <= len(nonce) <= 64 or not _nonces.check_and_add(nonce, now):
        raise TunnelError(409, "이미 처리한 요청이에요")
    path = inner.get("p")
    if inner.get("m") not in METHODS or not isinstance(path, str) or not path.startswith("/api/") \
            or path.split("?", 1)[0] == TUNNEL_PATH:
        raise TunnelError(400, "잘못된 요청이에요")
    return aes, kid, inner


def _multipart(files: list[dict], fields: dict | None = None) -> tuple[bytes, str]:
    """앱이 보낸 파일들로 multipart/form-data 본문을 만든다."""
    boundary = "ax" + secrets.token_hex(16)
    out = bytearray()
    for k, v in (fields or {}).items():
        out += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for f in files:
        name = str(f.get("name") or "file").replace('"', "")
        field = str(f["field"]).replace('"', "")
        ctype = str(f.get("type") or "application/octet-stream")
        out += (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n").encode()
        out += base64.b64decode(f["b64"]) + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def inner_request(inner: dict) -> tuple[str, str, bytes, list[tuple[bytes, bytes]], bytes]:
    """(메서드, 경로, 쿼리, 헤더, 본문)"""
    path, _, query = inner["p"].partition("?")
    headers = {str(k).lower(): str(v) for k, v in (inner.get("h") or {}).items()
               if str(k).lower() not in {"host", "content-length", "transfer-encoding", "connection"}}
    if inner.get("f"):
        body, headers["content-type"] = _multipart(inner["f"])
    else:
        body = base64.b64decode(inner["b"]) if inner.get("b") else b""
    headers["content-length"] = str(len(body))
    hdrs = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    return inner["m"], unquote(path), query.encode(), hdrs, body


# ── 응답 조각 ─────────────────────────────────────────────────────────────────
class FrameWriter:
    def __init__(self, aes: bytes, kid: str):
        self.gcm, self.kid, self.i = AESGCM(aes), kid, 0

    def frame(self, kind: int, data: bytes) -> bytes:
        ct = self.gcm.encrypt(res_iv(self.i), bytes([kind]) + data, res_aad(self.kid, self.i))
        self.i += 1
        return base64.b64encode(ct) + b"\n"


# ── ASGI 미들웨어 ─────────────────────────────────────────────────────────────
async def _send_json(send, status: int, data: dict) -> None:
    body = json.dumps(data, ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def _is_public(method: str, path: str) -> bool:
    return any(method == m and rx.match(path) for m, rx in _PUBLIC)


class TunnelMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or settings.api_encryption == "off":
            return await self.app(scope, receive, send)
        method, path = scope["method"], scope["path"]
        if path == KEY_PATH and method == "GET":
            try:
                key = _private_key().public_key()
            except TunnelError as e:
                return await _send_json(send, e.status, {"detail": e.detail})
            return await _send_json(send, 200, {"kid": kid_of(key), "public_key_pem": public_pem(key),
                                                "mode": settings.api_encryption})
        if path == TUNNEL_PATH and method == "POST":
            return await self._tunnel(scope, receive, send)
        if settings.api_encryption == "required" and path.startswith("/api/") and not _is_public(method, path):
            return await _send_json(send, 403, {"detail": "암호화된 요청만 받아요. 앱을 업데이트해 주세요"})
        return await self.app(scope, receive, send)

    async def _tunnel(self, scope, receive, send):
        raw = bytearray()
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            raw += msg.get("body", b"")
            if len(raw) > MAX_ENVELOPE_BYTES:
                return await _send_json(send, 413, {"detail": "요청이 너무 커요"})
            if not msg.get("more_body"):
                break
        try:
            aes, kid, inner = open_envelope(bytes(raw))
            method, path, query, headers, body = inner_request(inner)
        except TunnelError as e:
            log.warning("거절 %s: %s", e.status, e.detail)
            return await _send_json(send, e.status, {"detail": e.detail})

        sub = {**scope, "method": method, "path": path, "raw_path": path.encode(), "query_string": query,
               "headers": headers, "ax_tunnel": True}
        writer = FrameWriter(aes, kid)
        state = {"sent_body": False, "status": 0, "started": False, "ended": False}

        async def inner_receive():
            if not state["sent_body"]:
                state["sent_body"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()           # 앱이 연결을 끊으면 http.disconnect 가 온다

        async def inner_send(msg):
            if msg["type"] == "http.response.start":
                state["status"] = msg["status"]
                ctype = next((v.decode("latin-1") for k, v in msg.get("headers", []) if k.lower() == b"content-type"),
                             "")
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                                        (b"cache-control", b"no-store"), (b"x-ax-tunnel", b"1")]})
                state["started"] = True
                head = json.dumps({"s": msg["status"], "h": {"content-type": ctype}}).encode()
                await send({"type": "http.response.body", "body": writer.frame(FRAME_HEAD, head), "more_body": True})
            elif msg["type"] == "http.response.body":
                chunk = msg.get("body", b"")
                more = msg.get("more_body", False)
                out = writer.frame(FRAME_BODY, chunk) if chunk else b""
                if not more:
                    out += writer.frame(FRAME_END, b"")
                    state["ended"] = True
                await send({"type": "http.response.body", "body": out, "more_body": more})

        await self.app(sub, inner_receive, inner_send)
        if state["started"] and not state["ended"]:
            await send({"type": "http.response.body", "body": b"", "more_body": False})   # 끝 조각 없이 닫힘 → 앱은 오류
        log.info("%s %s %s", method, path, state["status"])
