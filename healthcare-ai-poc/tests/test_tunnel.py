"""앱 ↔ 서버 암호화 터널 테스트 — 규격대로 만든 파이썬 클라이언트로 봉투를 보내 본다 (앱 TS 구현과 같은 규격)."""
import base64
import json
import os
import secrets
import time

import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from fastapi import FastAPI, File, Header, Request, UploadFile  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.crypto import keys, tunnel  # noqa: E402

OAEP = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


@pytest.fixture(scope="module")
def keyfile(tmp_path_factory):
    path = tmp_path_factory.mktemp("keys") / "api_rsa.pem"
    kid, pem = keys.generate(path)
    return path, kid


def _app():
    app = FastAPI()

    @app.get("/api/echo/{uid}")
    def echo(uid: str, q: str = "", authorization: str | None = Header(None)):
        return {"uid": uid, "q": q, "auth": authorization}

    @app.post("/api/echo")
    async def echo_post(req: Request):
        return {"got": await req.json(), "tunnel": bool(req.scope.get("ax_tunnel"))}

    @app.post("/api/upload/{uid}")
    async def upload(uid: str, image: UploadFile = File(...)):
        data = await image.read()
        return {"uid": uid, "name": image.filename, "type": image.content_type, "size": len(data),
                "head": data[:4].hex()}

    @app.get("/api/stream")
    def stream():
        def gen():
            for i in range(3):
                yield f"data: {i}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/api/missing")
    def missing():
        from fastapi import HTTPException
        raise HTTPException(404, "없음")

    @app.get("/api/game/sponsored/{sid}/photo")
    def photo(sid: int):
        return {"photo": sid}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    app.add_middleware(tunnel.TunnelMiddleware)
    return TestClient(app)


@pytest.fixture
def client(keyfile, monkeypatch):
    monkeypatch.setattr(settings, "api_rsa_key_path", str(keyfile[0]))
    monkeypatch.setattr(settings, "api_encryption", "optional")
    return _app()


class Box:
    """규격대로 봉투를 만들고 응답 조각을 푸는 참고용 클라이언트."""

    def __init__(self, keyfile):
        self.pub = keys.load_private_key(str(keyfile[0])).public_key()
        self.kid = keyfile[1]

    def seal(self, method, path, headers=None, body=None, files=None, ts=None, nonce=None, kid=None):
        self.key = AESGCM.generate_key(256)
        inner = {"m": method, "p": path, "h": headers or {}, "b": base64.b64encode(body).decode() if body else None,
                 "f": files, "ts": ts if ts is not None else int(time.time() * 1000),
                 "n": nonce or secrets.token_hex(16)}
        kid = kid or self.kid
        ct = AESGCM(self.key).encrypt(tunnel.IV_REQ, json.dumps(inner).encode(), tunnel.req_aad(kid))
        return {"v": 1, "kid": kid, "ek": base64.b64encode(self.pub.encrypt(self.key, OAEP)).decode(),
                "ct": base64.b64encode(ct).decode()}

    def open(self, text):
        gcm, out, head, ended = AESGCM(self.key), b"", None, False
        for i, line in enumerate(x for x in text.split("\n") if x):
            pt = gcm.decrypt(tunnel.res_iv(i), base64.b64decode(line), tunnel.res_aad(self.kid, i))
            kind, data = pt[0], pt[1:]
            if kind == tunnel.FRAME_HEAD:
                head = json.loads(data)
            elif kind == tunnel.FRAME_BODY:
                out += data
            elif kind == tunnel.FRAME_END:
                ended = True
        assert ended, "끝 조각이 없다"
        return head["s"], head["h"], out


def test_request_and_response_are_hidden_and_round_trip(client, keyfile):
    box = Box(keyfile)
    env = box.seal("GET", "/api/echo/user-123?q=%EC%95%88%EB%85%95", {"Authorization": "Bearer secret-token"})
    raw = json.dumps(env)
    assert "user-123" not in raw and "secret-token" not in raw          # 주소·토큰이 밖에서 안 보인다
    r = client.post("/api/x", json=env)
    assert r.status_code == 200 and r.headers["x-ax-tunnel"] == "1"
    assert "user-123" not in r.text                                       # 응답도 안 보인다
    status, _, body = box.open(r.text)
    assert status == 200 and json.loads(body) == {"uid": "user-123", "q": "안녕", "auth": "Bearer secret-token"}


def test_post_json_and_inner_status_codes(client, keyfile):
    box = Box(keyfile)
    r = client.post("/api/x", json=box.seal("POST", "/api/echo", {"content-type": "application/json"},
                                            json.dumps({"a": 1}).encode()))
    assert json.loads(box.open(r.text)[2]) == {"got": {"a": 1}, "tunnel": True}
    r = client.post("/api/x", json=box.seal("GET", "/api/missing"))
    status, _, body = box.open(r.text)
    assert status == 404 and json.loads(body)["detail"] == "없음"       # 안쪽 상태코드가 그대로 전달된다


def test_file_upload_is_rebuilt_as_multipart(client, keyfile):
    box = Box(keyfile)
    jpg = b"\xff\xd8\xff\xe0" + os.urandom(5000)
    files = [{"field": "image", "name": "food.jpg", "type": "image/jpeg", "b64": base64.b64encode(jpg).decode()}]
    r = client.post("/api/x", json=box.seal("POST", "/api/upload/u1", files=files))
    assert json.loads(box.open(r.text)[2]) == {"uid": "u1", "name": "food.jpg", "type": "image/jpeg",
                                               "size": len(jpg), "head": "ffd8ffe0"}


def test_streaming_response_arrives_in_encrypted_frames(client, keyfile):
    box = Box(keyfile)
    r = client.post("/api/x", json=box.seal("GET", "/api/stream"))
    status, headers, body = box.open(r.text)
    assert status == 200 and headers["content-type"].startswith("text/event-stream")
    assert body.decode() == "data: 0\n\ndata: 1\n\ndata: 2\n\n"
    assert len([x for x in r.text.split("\n") if x]) >= 3                 # 머리 + 본문 조각(들) + 끝


def test_replay_old_and_tampered_requests_are_rejected(client, keyfile):
    box = Box(keyfile)
    env = box.seal("GET", "/api/echo/u", nonce="n" * 32)
    assert client.post("/api/x", json=env).status_code == 200
    assert client.post("/api/x", json=env).status_code == 409             # 같은 봉투 다시 보내기
    old = box.seal("GET", "/api/echo/u", ts=int((time.time() - 3600) * 1000))
    assert client.post("/api/x", json=old).status_code == 401             # 한 시간 전 요청
    bad = box.seal("GET", "/api/echo/u")
    ct = bytearray(base64.b64decode(bad["ct"]))
    ct[5] ^= 1
    bad["ct"] = base64.b64encode(bytes(ct)).decode()
    assert client.post("/api/x", json=bad).status_code == 401             # 한 바이트라도 바뀌면 못 연다
    assert client.post("/api/x", json=box.seal("GET", "/api/echo/u", kid="0" * 16)).status_code == 401
    assert client.post("/api/x", content=b"not json").status_code == 400
    assert client.post("/api/x", json=box.seal("POST", "/api/x")).status_code == 400   # 터널 안의 터널 금지


def test_required_mode_blocks_plain_api_but_keeps_public_paths(client, keyfile, monkeypatch):
    box = Box(keyfile)
    assert client.get("/api/echo/u").status_code == 200                   # optional: 평문도 받는다 (전환 기간)
    monkeypatch.setattr(settings, "api_encryption", "required")
    assert client.get("/api/echo/u").status_code == 403
    assert client.get("/api/game/sponsored/3/photo").status_code == 200   # 공개 사진
    assert client.get("/health").status_code == 200
    info = client.get("/api/crypto/key").json()
    assert info["kid"] == keyfile[1] and "BEGIN PUBLIC KEY" in info["public_key_pem"]
    r = client.post("/api/x", json=box.seal("GET", "/api/echo/u"))
    assert box.open(r.text)[0] == 200                                     # 암호화하면 된다


def test_missing_server_key_and_off_mode(client, keyfile, monkeypatch, tmp_path):
    box = Box(keyfile)
    monkeypatch.setattr(settings, "api_rsa_key_path", str(tmp_path / "없음.pem"))
    assert client.post("/api/x", json=box.seal("GET", "/api/echo/u")).status_code == 503
    monkeypatch.setattr(settings, "api_encryption", "off")
    assert client.post("/api/x", json={}).status_code in (404, 405)       # 터널이 꺼져 있다


def test_keygen_refuses_to_overwrite_and_writes_private_file_600(keyfile):
    path, _ = keyfile
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    with pytest.raises(FileExistsError):
        keys.generate(path)
    pub = keys.load_private_key(str(path)).public_key()
    module = keys.app_key_module(keys.kid_of(pub), keys.public_pem(pub))
    assert "SERVER_KEY_ID" in module and "PRIVATE" not in module
