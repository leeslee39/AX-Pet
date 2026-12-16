"""현재 위치 확보 공통 헬퍼 — 앱에 실시간 GPS를 요청하고 위치를 돌려준다.

park·weather처럼 '어디'에 의존하는 스킬이 공유한다. 호출 맥락에 따라 동작이 다르다:

- 라이브(상담 스트리밍): 앱에 실시간 GPS를 요청해 새 좌표를 받는다.
- 백그라운드(코칭 스케줄/trigger): 앱과의 실시간 연결이 없으므로 요청을 생략하고
  (15초 죽은 대기 방지) 마지막으로 저장된 위치를 사용한다.

신선도 정책(max_age_min):
- 정수: 그 분(分) 이내 위치만 허용. 옛 좌표뿐이면 None → 스킬이 "위치 못 받음"으로 정직 응답.
  (예: 근처 공원처럼 정밀한 거리 계산이 필요한 경우)
- None: 나이 제한 없이 마지막 저장 위치를 그대로 사용.
  (예: 날씨 — 도시 단위라 마지막 GPS면 충분)
"""
from __future__ import annotations

import logging
from datetime import timedelta

log = logging.getLogger("gps")


def _recent_location(user_id: str, minutes: int):
    """minutes 안에 저장된 가장 최근 위치 (없으면 None)."""
    from app.db.sql_store import get_session, LocationHistory
    from app.utils.timeutil import now_kst
    session = get_session()
    try:
        loc = (session.query(LocationHistory).filter_by(user_id=user_id)
               .order_by(LocationHistory.recorded_at.desc()).first())
    finally:
        session.close()
    if loc and loc.recorded_at and now_kst() - loc.recorded_at <= timedelta(minutes=minutes):
        return loc
    return None


def resolve_current_location(
    user_id: str, *, request: bool = True, timeout: float | None = None, max_age_min: int | None = 5
):
    """위치 한 건을 반환 (없으면 None). 동작·신선도 정책은 모듈 docstring 참고."""
    from app.db.sql_store import get_session, LocationHistory
    from app.utils.streaming import _event_writer
    from app.utils.timeutil import now_kst

    live = _event_writer.get() is not None  # 라이브 스트리밍(앱 연결) 여부
    if timeout is None:
        from app.config import settings
        timeout = settings.live_sync_wait_s

    # 지도·산책 중 위치가 계속 쌓이므로, 최근 위치가 있으면 앱에 묻고 기다리지 않는다
    # (상담 중 요청은 답이 흘러나오기 시작한 뒤에야 앱에 닿아 매번 시간만 잡아먹었다)
    from app.config import settings as _s
    fresh = _recent_location(user_id, _s.fresh_location_min) if request else None
    if fresh is not None:
        log.info("[%s] 위치 채택(최근 %d분 안 저장 위치, 앱에 묻지 않음): %.5f, %.5f",
                 user_id, _s.fresh_location_min, fresh.lat, fresh.lng)
        return fresh

    synced = False
    if request and live:
        from app.utils.streaming import write_event
        from app.utils.sync_events import wait_for_gps_sync

        log.info("[%s] gps_request 발사 → 앱 응답 %.0f초 대기", user_id, timeout)
        write_event({"type": "gps_request"})
        synced = wait_for_gps_sync(user_id, timeout=timeout)
        log.info("[%s] 앱 응답 %s", user_id, "수신(신선)" if synced else f"없음(타임아웃 {timeout:.0f}s)")
    elif request and not live:
        log.info("[%s] 백그라운드 호출 — 실시간 GPS 요청 생략, 마지막 저장 위치 사용", user_id)

    session = get_session()
    try:
        loc = (session.query(LocationHistory).filter_by(user_id=user_id)
               .order_by(LocationHistory.recorded_at.desc()).first())
    finally:
        session.close()

    if not loc:
        log.info("[%s] 저장된 위치 없음 → None", user_id)
        return None

    age_min = (now_kst() - loc.recorded_at).total_seconds() / 60 if loc.recorded_at else None
    if synced:
        log.info("[%s] 위치 채택(앱 실시간): %.5f, %.5f", user_id, loc.lat, loc.lng)
        return loc
    if max_age_min is None:
        log.info("[%s] 위치 채택(마지막 GPS, 나이 무관 %.0f분 전): %.5f, %.5f",
                 user_id, age_min if age_min is not None else -1, loc.lat, loc.lng)
        return loc
    if loc.recorded_at and (now_kst() - loc.recorded_at) <= timedelta(minutes=max_age_min):
        log.info("[%s] 위치 채택(최근 %.1f분 이내): %.5f, %.5f", user_id, age_min, loc.lat, loc.lng)
        return loc
    log.info("[%s] 옛 위치 거부(%.0f분 전, %.5f, %.5f) → None",
             user_id, age_min if age_min is not None else -1, loc.lat, loc.lng)
    return None
