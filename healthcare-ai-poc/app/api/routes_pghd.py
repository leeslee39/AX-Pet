import logging
from datetime import date as date_type, datetime
from fastapi import APIRouter
from pydantic import BaseModel
from app.db.sql_store import get_session, DailyStats, LocationHistory
from app.utils.timeutil import now_kst

router = APIRouter()


class GpsDebugRequest(BaseModel):
    stage: str
    detail: str = ""


@router.post("/gps_debug/{user_id}")
def gps_debug(user_id: str, body: GpsDebugRequest):
    """앱이 gps_request 처리 단계를 서버 로그로 보고 — 어디서 끊기는지 추적용."""
    logging.getLogger("gps-app").info("[%s] %s %s", user_id, body.stage, body.detail)
    return {"ok": True}


class PghdSyncRequest(BaseModel):
    steps: int = 0
    active_minutes: int = 0
    sedentary_minutes: int = 0
    heart_rate_avg: float | None = None
    sleep_hours: float | None = None


@router.post("/sync/{user_id}")
def sync_pghd(user_id: str, body: PghdSyncRequest):
    """오늘 PGHD 데이터를 DailyStats에 upsert한다."""
    session = get_session()
    try:
        today = date_type.today()
        record = session.query(DailyStats).filter_by(user_id=user_id, date=today).first()
        if record:
            record.step_count = body.steps
            record.active_minutes = body.active_minutes
            record.sedentary_minutes = body.sedentary_minutes
            record.heart_rate_avg = body.heart_rate_avg
            record.sleep_hours = body.sleep_hours
        else:
            session.add(DailyStats(
                user_id=user_id,
                date=today,
                step_count=body.steps,
                active_minutes=body.active_minutes,
                sedentary_minutes=body.sedentary_minutes,
                heart_rate_avg=body.heart_rate_avg,
                sleep_hours=body.sleep_hours,
            ))
        session.commit()
        from app.utils.sync_events import signal_pghd_synced
        signal_pghd_synced(user_id)
        return {"ok": True, "date": today.isoformat()}
    finally:
        session.close()


class GpsSyncRequest(BaseModel):
    lat: float
    lng: float
    address: str | None = None
    activity_type: str | None = None   # "walking" | "running" | "gym" 등
    recorded_at: str | None = None     # ISO 8601 (없으면 서버 시각)


@router.post("/gps/{user_id}")
def sync_gps(user_id: str, body: GpsSyncRequest):
    """운동 위치 한 건을 LocationHistory에 저장한다."""
    session = get_session()
    try:
        ts = datetime.fromisoformat(body.recorded_at) if body.recorded_at else now_kst()
        session.add(LocationHistory(
            user_id=user_id,
            lat=body.lat,
            lng=body.lng,
            address=body.address,
            activity_type=body.activity_type,
            recorded_at=ts,
        ))
        session.commit()
        import logging
        logging.getLogger("gps").info(
            "[%s] 앱 위치 POST 수신: %.5f, %.5f", user_id, body.lat, body.lng)
        from app.utils.sync_events import signal_gps_synced
        signal_gps_synced(user_id)   # 실시간 위치 요청을 기다리던 gps_skill 깨움
        return {"ok": True}
    finally:
        session.close()
