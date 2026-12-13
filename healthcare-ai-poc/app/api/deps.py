"""공용 FastAPI 의존성 — 관리자 키, 사용자 토큰."""
import hashlib
import hmac
import logging
import secrets

from fastapi import Header, HTTPException, Request

from app.config import settings
from app.db.sql_store import UserToken, get_session

log = logging.getLogger("auth")


def _is_admin(key: str | None) -> bool:
    return bool(settings.admin_key and key and hmac.compare_digest(key, settings.admin_key))


def require_admin(x_admin_key: str | None = Header(None)) -> None:
    """관리자 API 보호. .env 의 ADMIN_KEY 가 비어 있으면 관리자 API 는 아예 쓸 수 없다."""
    if not _is_admin(x_admin_key):
        raise HTTPException(403, "관리자 키가 필요합니다")


# ── 사용자 토큰 ────────────────────────────────────────────────────────────────

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(session, user_id: str) -> str:
    """새 토큰을 만들어 해시를 저장하고 원문을 돌려준다 (원문은 이때 한 번만 나간다). 있던 토큰은 바뀐다."""
    token = secrets.token_urlsafe(32)
    row = session.get(UserToken, user_id)
    if row:
        row.token_hash = hash_token(token)
    else:
        session.add(UserToken(user_id=user_id, token_hash=hash_token(token)))
    session.commit()
    return token


def token_owner(authorization: str | None) -> str | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    session = get_session()
    try:
        row = session.query(UserToken).filter_by(token_hash=hash_token(authorization[7:].strip())).first()
        return row.user_id if row else None
    finally:
        session.close()


def check_user(user_id: str, authorization: str | None, x_admin_key: str | None, where: str) -> None:
    """요청한 사람이 user_id 본인인지 확인한다. 관리자 키는 통과."""
    if settings.auth_mode == "off" or _is_admin(x_admin_key):
        return
    owner = token_owner(authorization)
    if owner == user_id:
        return
    if settings.auth_mode == "warn":
        log.warning("AUTH-WARN %s user=%s token=%s", where, user_id,
                    "없음" if not authorization else ("다른 사용자" if owner else "모름"))
        return
    if owner is None:
        raise HTTPException(401, "로그인이 필요합니다")
    raise HTTPException(403, "다른 사용자의 데이터입니다")


def require_user(request: Request, authorization: str | None = Header(None),
                 x_admin_key: str | None = Header(None)) -> None:
    """경로에 {user_id} 가 있는 API 는 그 사용자의 토큰이 있어야 한다.
    user_id 가 없는 경로(광고 사진 등)는 통과 — 그런 API 는 각자 관리자 키 등으로 확인한다."""
    user_id = request.path_params.get("user_id")
    if user_id is not None:
        check_user(user_id, authorization, x_admin_key, f"{request.method} {request.url.path}")
