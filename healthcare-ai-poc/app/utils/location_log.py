"""사용자의 실제 위치를 LocationHistory 에 남긴다 — 날씨·근처 공원·GPS 도구가 이 기록을 쓴다.

AI 도구가 그때그때 앱에 위치를 물어보는 방식은 앱에 거의 닿지 않아(2일간 위치 없음 130여 회),
앱이 이미 보내는 '진짜 위치'(산책 시작·산책 중 보고·간식 줍기)를 그대로 기록한다.
지도 간식·산책로 조회는 지도 칸의 가운데 좌표라 사용자 위치가 아니므로 쓰지 않는다.
같은 사람의 기록은 MIN_GAP_S 안에 MIN_MOVE_M 보다 적게 움직였으면 건너뛴다 (산책 중 10초마다 오는 보고).
"""
import logging
import math
from datetime import timedelta

from app.db.sql_store import LocationHistory, get_session
from app.utils.timeutil import now_kst

log = logging.getLogger("gps")

MIN_GAP_S = 120
MIN_MOVE_M = 100


def _dist_m(lat1, lng1, lat2, lng2) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lng2 - lng1) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def record_location(user_id: str, lat: float, lng: float, activity: str) -> bool:
    """기록했으면 True. 실패해도 게임 요청을 막지 않는다."""
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return False
    session = get_session()
    try:
        now = now_kst()
        last = (session.query(LocationHistory).filter_by(user_id=user_id)
                .order_by(LocationHistory.recorded_at.desc()).first())
        if last and last.recorded_at and now - last.recorded_at < timedelta(seconds=MIN_GAP_S) \
                and _dist_m(last.lat, last.lng, lat, lng) < MIN_MOVE_M:
            return False
        session.add(LocationHistory(user_id=user_id, lat=lat, lng=lng, activity_type=activity, recorded_at=now))
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        log.warning("[%s] 위치 기록 실패: %s", user_id, e)
        return False
    finally:
        session.close()
