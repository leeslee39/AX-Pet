from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db.sql_store import get_session, User

router = APIRouter()


class UserCreate(BaseModel):
    user_id: str
    name: str
    age: int | None = None
    gender: str | None = None


@router.post("/")
def create_user(body: UserCreate):
    session = get_session()
    if session.query(User).filter_by(user_id=body.user_id).first():
        session.close()
        raise HTTPException(409, "이미 존재하는 user_id입니다")
    session.add(User(**body.model_dump()))
    session.commit()
    session.close()
    return {"user_id": body.user_id, "status": "created"}


@router.get("/{user_id}")
def get_user(user_id: str):
    session = get_session()
    user = session.query(User).filter_by(user_id=user_id).first()
    session.close()
    if not user:
        raise HTTPException(404, "사용자를 찾을 수 없습니다")
    return {"user_id": user.user_id, "name": user.name, "age": user.age, "gender": user.gender}
