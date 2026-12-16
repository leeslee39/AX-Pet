"""GPS 스킬 — 앱에 실시간 현재 위치를 요청 후 최근 LocationHistory 조회."""
from app.agents.skills.base import SkillResult
from app.config import settings

name = "gps"
description = "앱에서 현재 위치를 받아 최근 운동 위치·경로 데이터 조회 (날씨·야외운동 추천에 활용)"


def run(user_id: str, days: int = 7, **kwargs) -> SkillResult:
    from datetime import timedelta
    from app.db.sql_store import get_session, LocationHistory
    from app.utils.timeutil import now_kst
    from app.utils.streaming import write_event
    from app.utils.sync_events import wait_for_gps_sync

    # 앱에 실시간 위치 요청 → 앱이 POST /api/pghd/gps 할 때까지 대기 (PGHD와 동일 패턴)
    # 앱과 실시간으로 연결된 상담에서만 잠깐 기다린다. 코칭 스케줄 같은 백그라운드 호출은 앱이 답할 수 없어
    # 매번 10초를 그냥 기다렸다(12/1 이후 앱 응답 0건). 그때는 저장된 데이터를 바로 쓴다.
    from app.utils.streaming import _event_writer
    from app.agents.skills.location import _recent_location
    if _event_writer.get() is not None and _recent_location(user_id, settings.fresh_location_min) is None:
        write_event({"type": "gps_request"})
        wait_for_gps_sync(user_id, timeout=settings.live_sync_wait_s)

    session = get_session()
    try:
        since = now_kst() - timedelta(days=days)
        records = (
            session.query(LocationHistory)
            .filter(
                LocationHistory.user_id == user_id,
                LocationHistory.recorded_at >= since,
            )
            .order_by(LocationHistory.recorded_at.desc())
            .limit(10)
            .all()
        )
        if not records:
            return SkillResult(name=name, content="최근 위치 데이터 없음")

        lines = []
        for r in records:
            place = r.address or f"({r.lat:.4f}, {r.lng:.4f})"
            activity = f" [{r.activity_type}]" if r.activity_type else ""
            lines.append(f"{r.recorded_at.strftime('%m-%d %H:%M')}: {place}{activity}")
        return SkillResult(name=name, content="\n".join(lines))
    except Exception as e:
        return SkillResult(name=name, content="", error=str(e))
    finally:
        session.close()
