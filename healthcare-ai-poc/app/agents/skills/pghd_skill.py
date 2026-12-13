"""PGHD 읽기 스킬 — 앱에 실시간 요청 후 최근 N일 DailyStats 조회."""
from datetime import date, timedelta
from app.agents.skills.base import SkillResult

name = "pghd"
description = "앱에서 최신 PGHD를 받아 최근 7일 걸음수·활동시간·수면·심박 데이터 조회"


def run(user_id: str, days: int = 7, **kwargs) -> SkillResult:
    from app.db.sql_store import get_session, DailyStats
    from app.utils.streaming import write_event
    from app.utils.sync_events import wait_for_pghd_sync

    # 앱에 실시간 PGHD 요청 → 앱이 syncPghdToServer 호출할 때까지 대기
    write_event({"type": "pghd_request"})
    wait_for_pghd_sync(user_id, timeout=10.0)

    session = get_session()
    try:
        start = date.today() - timedelta(days=days)
        stats = (
            session.query(DailyStats)
            .filter(DailyStats.user_id == user_id, DailyStats.date >= start)
            .order_by(DailyStats.date)
            .all()
        )
        if not stats:
            return SkillResult(name=name, content="최근 PGHD 데이터 없음")

        lines = []
        for s in stats:
            hr = f", 심박={s.heart_rate_avg:.0f}bpm" if s.heart_rate_avg else ""
            sl = f", 수면={s.sleep_hours}h" if s.sleep_hours else ""
            lines.append(
                f"{s.date}: 걸음={s.step_count}, 활동={s.active_minutes}분, 좌식={s.sedentary_minutes}분{hr}{sl}"
            )
        return SkillResult(name=name, content="\n".join(lines))
    except Exception as e:
        return SkillResult(name=name, content="", error=str(e))
    finally:
        session.close()
