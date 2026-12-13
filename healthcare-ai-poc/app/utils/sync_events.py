"""사용자별 실시간 동기화 이벤트 — 스킬이 앱에 요청 후 응답을 기다릴 때 사용.

서버가 SSE로 '요청' 이벤트(pghd_request·gps_request)를 쏘고, 앱이 해당 데이터를 POST하면
엔드포인트가 signal_*를 호출해 대기 중인 스킬을 깨운다. (kind별로 격리)
"""
import threading

_lock = threading.Lock()
_events: dict[str, threading.Event] = {}   # key: "{kind}:{user_id}"


def _get_or_create(kind: str, user_id: str) -> threading.Event:
    key = f"{kind}:{user_id}"
    with _lock:
        if key not in _events:
            _events[key] = threading.Event()
        return _events[key]


def wait_for_sync(kind: str, user_id: str, timeout: float = 10.0) -> bool:
    """앱이 해당 kind 데이터를 보낼 때까지 최대 timeout초 대기. 도착하면 True."""
    event = _get_or_create(kind, user_id)
    event.clear()
    return event.wait(timeout=timeout)


def signal_synced(kind: str, user_id: str) -> None:
    """sync 엔드포인트 호출 시 대기 중인 스킬을 깨운다."""
    with _lock:
        ev = _events.get(f"{kind}:{user_id}")
    if ev:
        ev.set()


# ── kind별 래퍼 (가독성) ──────────────────────────────────────────────
def wait_for_pghd_sync(user_id: str, timeout: float = 10.0) -> bool:
    return wait_for_sync("pghd", user_id, timeout)


def signal_pghd_synced(user_id: str) -> None:
    signal_synced("pghd", user_id)


def wait_for_gps_sync(user_id: str, timeout: float = 10.0) -> bool:
    return wait_for_sync("gps", user_id, timeout)


def signal_gps_synced(user_id: str) -> None:
    signal_synced("gps", user_id)
