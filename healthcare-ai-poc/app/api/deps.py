"""공용 FastAPI 의존성."""
import hmac

from fastapi import Header, HTTPException

from app.config import settings


def require_admin(x_admin_key: str | None = Header(None)) -> None:
    """관리자 API 보호. .env 의 ADMIN_KEY 가 비어 있으면 관리자 API 는 아예 쓸 수 없다."""
    if not settings.admin_key or not x_admin_key or not hmac.compare_digest(x_admin_key, settings.admin_key):
        raise HTTPException(403, "관리자 키가 필요합니다")
