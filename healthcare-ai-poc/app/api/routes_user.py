from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.api.deps import _is_admin, issue_token, require_user
from app.config import settings
from app.db.sql_store import get_session, User, UserToken

router = APIRouter()


class UserCreate(BaseModel):
    user_id: str
    name: str
    age: int | None = None
    gender: str | None = None


@router.post("/")
def create_user(body: UserCreate):
    """가입. 응답의 token 을 앱이 보관해 이후 모든 요청에 Authorization: Bearer 로 보낸다."""
    session = get_session()
    try:
        if session.query(User).filter_by(user_id=body.user_id).first():
            raise HTTPException(409, "이미 존재하는 user_id입니다")
        session.add(User(**body.model_dump()))
        session.commit()
        token = issue_token(session, body.user_id)
    finally:
        session.close()
    return {"user_id": body.user_id, "status": "created", "token": token}


@router.post("/{user_id}/token")
def claim_token(user_id: str, x_admin_key: str | None = Header(None)):
    """토큰 발급.
    - 토큰 기능 이전에 가입한 사용자: 전환 기간(AUTH_LEGACY_CLAIM=true)에 한 번만 받아 갈 수 있다.
    - 관리자 키가 있으면 언제든 새로 발급(기존 토큰은 무효) — 폰을 바꿨거나 토큰을 잃어버렸을 때."""
    session = get_session()
    try:
        if not session.query(User).filter_by(user_id=user_id).first():
            raise HTTPException(404, "사용자를 찾을 수 없습니다")
        if not _is_admin(x_admin_key):
            if session.get(UserToken, user_id):
                raise HTTPException(409, "이미 토큰이 발급된 사용자입니다")
            if not settings.auth_legacy_claim:
                raise HTTPException(403, "토큰 발급 기간이 끝났습니다")
        return {"user_id": user_id, "token": issue_token(session, user_id)}
    finally:
        session.close()


@router.get("/{user_id}", dependencies=[Depends(require_user)])
def get_user(user_id: str):
    session = get_session()
    user = session.query(User).filter_by(user_id=user_id).first()
    session.close()
    if not user:
        raise HTTPException(404, "사용자를 찾을 수 없습니다")
    return {"user_id": user.user_id, "name": user.name, "age": user.age, "gender": user.gender}
