"""사용자 토큰 인증 테스트 — users 라우터 + {user_id} 경로를 가진 game 라우터로 본다."""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api import routes_game, routes_user
from app.api.deps import require_user
from app.config import settings
from app.db.sql_store import UserToken, User, get_session, init_db


@pytest.fixture
def client(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "auth_mode", "enforce")
    monkeypatch.setattr(settings, "auth_legacy_claim", False)
    monkeypatch.setattr(settings, "admin_key", "adm")
    monkeypatch.setattr(routes_game, "_load_server_persona", lambda uid: None)
    app = FastAPI()
    app.include_router(routes_user.router, prefix="/api/users")
    app.include_router(routes_game.router, prefix="/api/game", dependencies=[Depends(require_user)])
    return TestClient(app)


def _signup(c, uid):
    r = c.post("/api/users/", json={"user_id": uid, "name": "테스트"})
    assert r.status_code == 200
    return r.json()["token"]


def _bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_signup_gives_token_and_only_owner_can_read(client):
    ta, tb = _signup(client, "auth-a"), _signup(client, "auth-b")
    assert client.get("/api/users/auth-a").status_code == 401                      # 토큰 없음
    assert client.get("/api/users/auth-a", headers=_bearer("junk")).status_code == 401
    assert client.get("/api/users/auth-a", headers=_bearer(tb)).status_code == 403  # 남의 토큰
    assert client.get("/api/users/auth-a", headers=_bearer(ta)).status_code == 200
    assert client.get("/api/game/state/auth-a", headers=_bearer(tb)).status_code == 403
    assert client.get("/api/game/state/auth-a", headers=_bearer(ta)).status_code == 200
    assert client.get("/api/game/state/auth-a", headers={"X-Admin-Key": "adm"}).status_code == 200
    # 서버에는 원문이 아니라 해시만
    s = get_session()
    assert s.get(UserToken, "auth-a").token_hash != ta
    s.close()


def test_signup_twice_does_not_leak_a_token(client):
    _signup(client, "auth-dup")
    r = client.post("/api/users/", json={"user_id": "auth-dup", "name": "x"})
    assert r.status_code == 409 and "token" not in r.json()


def test_legacy_user_claims_once_only_during_transition(client, monkeypatch):
    s = get_session(); s.add(User(user_id="auth-old", name="기존")); s.commit(); s.close()
    assert client.post("/api/users/auth-old/token").status_code == 403             # 기간 아님
    monkeypatch.setattr(settings, "auth_legacy_claim", True)
    r = client.post("/api/users/auth-old/token")
    assert r.status_code == 200
    assert client.get("/api/users/auth-old", headers=_bearer(r.json()["token"])).status_code == 200
    assert client.post("/api/users/auth-old/token").status_code == 409             # 두 번째는 안 됨
    assert client.post("/api/users/nobody/token").status_code == 404
    # 관리자는 재발급 가능 — 이전 토큰은 무효
    r2 = client.post("/api/users/auth-old/token", headers={"X-Admin-Key": "adm"})
    assert r2.status_code == 200
    assert client.get("/api/users/auth-old", headers=_bearer(r.json()["token"])).status_code == 401
    assert client.get("/api/users/auth-old", headers=_bearer(r2.json()["token"])).status_code == 200


def test_warn_mode_lets_requests_through(client, monkeypatch):
    _signup(client, "auth-w")
    monkeypatch.setattr(settings, "auth_mode", "warn")
    assert client.get("/api/game/state/auth-w").status_code == 200


def test_paths_without_user_id_are_not_blocked(client):
    # 광고 사진은 공용 — 토큰 없이도 (사진이 없으면 404)
    assert client.get("/api/game/sponsored/999999/photo").status_code == 404


def test_every_user_route_is_protected():
    """{user_id} 경로를 가진 라우터가 모두 require_user 로 감싸져 있는지 (새 라우터를 빠뜨리지 않게)."""
    src = open("app/main.py", encoding="utf-8").read()
    for name in ("coach", "pghd", "goals", "diet", "game"):
        line = next(l for l in src.splitlines() if f"routes_{name}.router" in l)
        assert "dependencies=USER" in line, name
    chat = open("app/api/routes_chat.py", encoding="utf-8").read()
    assert "check_user(body.user_id" in chat
