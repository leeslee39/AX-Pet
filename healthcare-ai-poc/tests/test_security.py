"""관리자 API·API 설명서 공개 여부 테스트 (LLM·벡터DB 불필요 — 설정 라우터만 띄운다)."""
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api import routes_settings
from app.api.deps import require_admin
from app.config import settings


def _client():
    app = FastAPI()
    app.include_router(routes_settings.router, prefix="/api/settings", dependencies=[Depends(require_admin)])
    return TestClient(app)


def test_settings_api_needs_admin_key(monkeypatch):
    monkeypatch.setattr(settings, "admin_key", "s3cret")
    monkeypatch.setattr(settings, "ollama_base_url", "http://localhost:11434")
    c = _client()
    assert c.get("/api/settings/").status_code == 403
    assert c.get("/api/settings/prefetch-queue").status_code == 403
    r = c.patch("/api/settings/ollama-url", json={"base_url": "http://evil.example:11434"})
    assert r.status_code == 403 and settings.ollama_base_url == "http://localhost:11434"   # 바뀌지 않았다
    assert c.get("/api/settings/", headers={"X-Admin-Key": "wrong"}).status_code == 403
    assert c.get("/api/settings/", headers={"X-Admin-Key": "s3cret"}).status_code == 200


def test_admin_api_is_closed_when_no_key_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "admin_key", "")
    c = _client()
    assert c.get("/api/settings/", headers={"X-Admin-Key": ""}).status_code == 403


def test_docs_can_be_hidden():
    import importlib, sys
    src = open("app/main.py", encoding="utf-8").read()
    assert 'docs_url="/docs" if settings.api_docs else None' in src
    assert 'openapi_url="/openapi.json" if settings.api_docs else None' in src
    assert "dependencies=[Depends(require_admin)]" in src
