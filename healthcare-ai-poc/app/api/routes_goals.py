from datetime import date as date_type, datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db.sql_store import get_session, LongTermGoal, GoalProgress

router = APIRouter()


def _delete_goal_with_progress(session, goal) -> None:
    """목표 1건과 그 진행 기록을 모두 삭제한다(커밋은 호출부 담당)."""
    session.query(GoalProgress).filter_by(goal_id=goal.id).delete()
    session.delete(goal)


class GoalCreateRequest(BaseModel):
    goal_type: str
    description: str
    target_value: float | None = None
    current_value: float | None = None
    unit: str | None = None
    target_date: str | None = None   # YYYY-MM-DD


class ProgressCreateRequest(BaseModel):
    value: float
    note: str | None = None


@router.get("/{user_id}")
def get_goals(user_id: str):
    session = get_session()
    try:
        goals = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .order_by(LongTermGoal.created_at.desc())
            .all()
        )
        result = []
        for g in goals:
            last = (
                session.query(GoalProgress)
                .filter_by(goal_id=g.id)
                .order_by(GoalProgress.recorded_at.desc())
                .first()
            )
            progress_pct = None
            if (g.current_value is not None and g.target_value is not None
                    and g.current_value != g.target_value):
                start = g.current_value          # 시작 baseline (불변)
                target = g.target_value
                current = last.value if last else g.current_value
                # 목표 방향으로 진행한 비율. 반대로 가면 음수 → 0으로 클램프.
                total = target - start
                done = current - start
                progress_pct = max(0.0, min(round(done / total * 100, 1), 100.0))

            result.append({
                "id": g.id,
                "goal_type": g.goal_type,
                "description": g.description,
                "target_value": g.target_value,
                "current_value": last.value if last else g.current_value,
                "unit": g.unit,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "progress_pct": progress_pct,
                "created_at": g.created_at.isoformat(),
            })
        return {"goals": result}
    finally:
        session.close()


@router.post("/{user_id}")
def create_goal(user_id: str, body: GoalCreateRequest):
    session = get_session()
    try:
        target_date = None
        if body.target_date:
            try:
                target_date = datetime.strptime(body.target_date, "%Y-%m-%d").date()
            except ValueError:
                raise HTTPException(status_code=400, detail="target_date must be YYYY-MM-DD")
        # 한 번에 목표 하나만 추적 — 기존 활성 목표가 있으면 삭제하고 교체한다.
        for old in session.query(LongTermGoal).filter_by(user_id=user_id, status="active").all():
            _delete_goal_with_progress(session, old)
        goal = LongTermGoal(
            user_id=user_id,
            goal_type=body.goal_type,
            description=body.description,
            target_value=body.target_value,
            current_value=body.current_value,
            unit=body.unit,
            target_date=target_date,
        )
        session.add(goal)
        session.commit()
        session.refresh(goal)
        return {"id": goal.id, "goal_type": goal.goal_type}
    finally:
        session.close()


@router.post("/{user_id}/{goal_id}/progress")
def record_progress(user_id: str, goal_id: int, body: ProgressCreateRequest):
    session = get_session()
    try:
        goal = session.query(LongTermGoal).filter_by(id=goal_id, user_id=user_id).first()
        if not goal:
            raise HTTPException(status_code=404, detail="Goal not found")
        # current_value는 시작 baseline → 보존. 최신값은 GoalProgress 행으로만 남긴다.
        session.add(GoalProgress(
            goal_id=goal_id,
            user_id=user_id,
            value=body.value,
            note=body.note,
        ))
        # 목표 방향으로 100% 이상 도달하면 추적 종료 → 목표·진행기록 삭제
        if goal.target_value is not None and goal.current_value is not None:
            total = goal.target_value - goal.current_value
            done = body.value - goal.current_value
            if total != 0 and done / total >= 1.0:
                _delete_goal_with_progress(session, goal)
        session.commit()
        return {"ok": True}
    finally:
        session.close()


@router.get("/{user_id}/{goal_id}/progress")
def get_progress(user_id: str, goal_id: int):
    session = get_session()
    try:
        goal = session.query(LongTermGoal).filter_by(id=goal_id, user_id=user_id).first()
        if not goal:
            raise HTTPException(status_code=404, detail="Goal not found")
        records = (
            session.query(GoalProgress)
            .filter_by(goal_id=goal_id)
            .order_by(GoalProgress.recorded_at.asc())
            .all()
        )
        history = [
            {
                "value": r.value,
                "note": r.note,
                "recorded_at": r.recorded_at.isoformat(),
            }
            for r in records
        ]
        return {
            "goal_id": goal_id,
            "description": goal.description,
            "target_value": goal.target_value,
            "unit": goal.unit,
            "history": history,
        }
    finally:
        session.close()


@router.patch("/{user_id}/{goal_id}/complete")
def complete_goal(user_id: str, goal_id: int):
    """목표 추적 종료 — 목표와 진행 기록을 삭제한다."""
    session = get_session()
    try:
        goal = session.query(LongTermGoal).filter_by(id=goal_id, user_id=user_id).first()
        if not goal:
            raise HTTPException(status_code=404, detail="Goal not found")
        _delete_goal_with_progress(session, goal)
        session.commit()
        return {"ok": True}
    finally:
        session.close()
