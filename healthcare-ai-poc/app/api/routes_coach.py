import json
from datetime import date
from fastapi import APIRouter
from app.graph.graph import graph
from app.graph.state import AgentState
from app.db.sql_store import get_session, CoachingHistory
from app.game.service import grant_daily_reward

router = APIRouter()


@router.get("/today/{user_id}")
def get_today_coaching(user_id: str):
    session = get_session()
    record = (
        session.query(CoachingHistory)
        .filter_by(user_id=user_id, date=date.today())
        .order_by(CoachingHistory.created_at.desc())
        .first()
    )
    session.close()
    if not record or not record.plan_json:
        return {"plan": None, "completion_status": "pending"}
    try:
        plan = json.loads(record.plan_json)
    except Exception:
        plan = None
    return {"plan": plan, "completion_status": record.completion_status}


@router.post("/trigger/{user_id}")
def trigger_coaching(user_id: str):
    state: AgentState = {
        "user_id": user_id,
        "session_date": date.today().isoformat(),
        "session_type": "daily_coaching",
        "messages": [],
        "persona_summary": None,
        "coaching_plan": None,
        "counsel_feedback": None,
        "persona_updated": False,
        "next_node": None,
        "counsel_turn": 0,
    }
    config = {"configurable": {"thread_id": f"coach:{user_id}:{date.today().isoformat()}"}}
    result = graph.invoke(state, config)
    raw = result.get("coaching_plan") or "{}"
    try:
        plan = json.loads(raw)
    except Exception:
        plan = None
    return {"user_id": user_id, "plan": plan}


@router.post("/complete/{user_id}")
def complete_coaching(user_id: str):
    session = get_session()
    record = (
        session.query(CoachingHistory)
        .filter_by(user_id=user_id, date=date.today())
        .order_by(CoachingHistory.created_at.desc())
        .first()
    )
    reward = None
    if record:
        record.completion_status = "done"
        reward = grant_daily_reward(session, user_id, "coaching")  # 펫 기본 밥 (하루 1회)
        session.commit()
    session.close()
    return {"ok": True, "reward": reward}
