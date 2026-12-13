"""식습관 미션 API — 오늘의 미션 조회 + 음식 사진 인증(비전 판정).

미션 자체는 코치 에이전트가 일일 코칭 플랜(plan_json.diet_mission)에 함께 생성한다.
여기서는 그 미션을 읽어 사용자에게 내려주고, 사용자가 찍은 사진을 판정해 결과를 저장한다.
"""
import json
import logging
from datetime import date
from pathlib import Path

from fastapi import APIRouter, File, UploadFile, HTTPException

from app.agents.diet_judge import judge_food, encode_image
from app.db.sql_store import get_session, CoachingHistory, DietMissionLog
from app.game.service import grant_daily_reward
from app.trace.tracer import trace_event

router = APIRouter()
log = logging.getLogger("routes_diet")

# 업로드 사진 저장 위치 (healthcare-ai-poc/uploads/diet/<user_id>/<date>.jpg)
_UPLOAD_DIR = Path(__file__).parents[2] / "uploads" / "diet"


def _today_mission(user_id: str) -> dict | None:
    """오늘 코칭 플랜에서 diet_mission을 읽어 반환. 없으면 None."""
    session = get_session()
    try:
        record = (
            session.query(CoachingHistory)
            .filter_by(user_id=user_id, date=date.today())
            .order_by(CoachingHistory.created_at.desc())
            .first()
        )
    finally:
        session.close()
    if not record or not record.plan_json:
        return None
    try:
        plan = json.loads(record.plan_json)
    except Exception:
        return None
    mission = plan.get("diet_mission")
    return mission if isinstance(mission, dict) else None


def _log_to_dict(row: DietMissionLog | None) -> dict:
    if not row:
        return {"status": "pending", "detected_food": None, "confidence": None,
                "reason": None, "attempts": 0}
    return {
        "status": row.status,
        "detected_food": row.detected_food,
        "confidence": row.confidence,
        "reason": row.reason,
        "attempts": row.attempts or 0,
    }


@router.get("/today/{user_id}")
def get_today_mission(user_id: str):
    """오늘의 식습관 미션 + 인증 상태."""
    mission = _today_mission(user_id)
    session = get_session()
    try:
        row = (
            session.query(DietMissionLog)
            .filter_by(user_id=user_id, date=date.today())
            .first()
        )
        result = _log_to_dict(row)
    finally:
        session.close()
    return {"mission": mission, "result": result}


@router.post("/verify/{user_id}")
async def verify_mission(user_id: str, image: UploadFile = File(...)):
    """음식 사진을 받아 오늘의 미션 달성 여부를 판정하고 결과를 저장/갱신한다."""
    mission = _today_mission(user_id)
    if not mission:
        raise HTTPException(status_code=404, detail="오늘의 식습관 미션이 없습니다. 먼저 코칭을 생성하세요.")

    image_bytes = await image.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="빈 이미지입니다.")

    # 사진 저장 (재촬영 시 덮어씀 — 하루 1장)
    user_dir = _UPLOAD_DIR / user_id
    user_dir.mkdir(parents=True, exist_ok=True)
    image_path = user_dir / f"{date.today().isoformat()}.jpg"
    image_path.write_bytes(image_bytes)

    # 비전 판정
    verdict = judge_food(mission, encode_image(image_bytes))
    status = "success" if verdict["success"] else "fail"
    trace_event("diet_judged", user_id=user_id, status=status,
                category=mission.get("category"), detected=verdict["detected_food"])

    # 로그 upsert (하루 1건)
    session = get_session()
    try:
        row = (
            session.query(DietMissionLog)
            .filter_by(user_id=user_id, date=date.today())
            .first()
        )
        if not row:
            row = DietMissionLog(user_id=user_id, date=date.today(), attempts=0)
            session.add(row)
        row.category = mission.get("category")
        row.title = mission.get("title")
        row.status = status
        row.detected_food = verdict["detected_food"]
        row.confidence = verdict["confidence"]
        row.reason = verdict["reason"]
        row.attempts = (row.attempts or 0) + 1
        row.image_path = str(image_path)
        reward = grant_daily_reward(session, user_id, "diet") if verdict["success"] else None
        session.commit()
        attempts = row.attempts
    finally:
        session.close()

    return {
        "success": verdict["success"],
        "detected_food": verdict["detected_food"],
        "confidence": verdict["confidence"],
        "reason": verdict["reason"],
        "attempts": attempts,
        "reward": reward,  # 펫 건강 샐러드 (성공 시 하루 1회)
    }
