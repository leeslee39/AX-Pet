"""실제 위치 기록 — 산책·간식 줍기 요청의 좌표를 남기고, 짧은 사이 같은 자리는 건너뛴다."""
from datetime import timedelta

from app.db.sql_store import LocationHistory, User, get_session, init_db
from app.utils import location_log


def _user(uid):
    init_db()
    s = get_session()
    if not s.get(User, uid):
        s.add(User(user_id=uid, name="위치"))
        s.commit()
    s.close()


def _count(uid):
    s = get_session()
    n = s.query(LocationHistory).filter_by(user_id=uid).count()
    s.close()
    return n


def test_records_then_skips_near_duplicates_but_keeps_real_moves(monkeypatch):
    _user("loc-a")
    assert location_log.record_location("loc-a", 37.4553, 127.1339, "walk") is True
    assert location_log.record_location("loc-a", 37.45531, 127.13391, "walk") is False   # 몇 m — 건너뜀
    assert location_log.record_location("loc-a", 37.4570, 127.1339, "walk") is True      # 약 190m 이동
    assert _count("loc-a") == 2
    # 2분이 지나면 같은 자리라도 다시 남긴다 (오래 머문 곳의 최신 시각)
    later = location_log.now_kst() + timedelta(seconds=location_log.MIN_GAP_S + 5)
    monkeypatch.setattr(location_log, "now_kst", lambda: later)
    assert location_log.record_location("loc-a", 37.4570, 127.1339, "walk") is True


def test_bad_coordinates_are_ignored():
    _user("loc-b")
    assert location_log.record_location("loc-b", 999, 127.0, "map") is False
    assert _count("loc-b") == 0


def test_weather_and_parks_can_use_recorded_location():
    from app.agents.skills.location import resolve_current_location
    _user("loc-c")
    location_log.record_location("loc-c", 37.4553, 127.1339, "map")
    loc = resolve_current_location("loc-c", request=False, max_age_min=30)
    assert loc is not None and abs(loc.lat - 37.4553) < 1e-6
