"""산책로(노이즈 스폰) 테스트 — 길 데이터는 test_game_walk 의 격자 도로를 쓴다."""
import pytest

from tests.test_game_walk import Clock, _grid_fetch, _make_user, client  # 격자 도로·클라이언트 재사용

from app.api import routes_game
from app.db.sql_store import get_session
from app.game import catalog, osm, trails, walk
from app.game.models import Trail

LAT, LNG = 35.3000, 128.7000      # 다른 테스트와 겹치지 않는 곳


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(routes_game, "_load_server_persona", lambda uid: None)
    monkeypatch.setattr(routes_game.settings, "game_admin_key", "test-admin")   # 다른 테스트가 설정을 먼저 불러와도 같게
    monkeypatch.setattr(routes_game, "trace_event", lambda *a, **k: None)
    monkeypatch.setattr(routes_game.settings, "game_osm_enabled", True)
    monkeypatch.setattr(osm, "_fetch_area", _grid_fetch)
    monkeypatch.setattr(osm, "_async_enabled", False)
    monkeypatch.setattr(trails, "_ensure", trails._build_missing)   # 스레드 대신 바로 만든다
    clock = Clock()
    monkeypatch.setattr(walk, "now_kst", clock)
    return clock


def _trails(uid, lat=LAT, lng=LNG):
    client.get(f"/api/game/trails/{uid}", params={"lat": lat, "lng": lng})          # 첫 조회가 생성을 시작
    return client.get(f"/api/game/trails/{uid}", params={"lat": lat, "lng": lng}).json()


def test_trails_only_appear_above_the_noise_threshold(monkeypatch):
    slot = "2026-12-11"
    some = trails.seeds_around(slot, LAT, LNG, 3000)
    assert some and some == trails.seeds_around(slot, LAT, LNG, 3000)               # 결정론적
    assert some.keys() != trails.seeds_around("2026-12-12", LAT, LNG, 3000).keys()  # 매일 바뀐다
    monkeypatch.setattr(catalog, "TRAIL_THRESHOLD", 9)
    assert trails.seeds_around(slot, LAT, LNG, 3000) == {}


def test_spurs_are_trimmed_into_a_ring():
    assert trails._trim_spurs([1, 2, 3, 9, 3, 4, 1]) == [1, 2, 3, 4, 1]             # 3→9→3 꼬리
    assert trails._trim_spurs([8, 1, 2, 3, 4, 1, 8]) == [1, 2, 3, 4, 1]             # 출발점이 꼬리 끝
    assert len(trails._trim_spurs([1, 2, 3, 2, 1])) <= 3                            # 왕복뿐이면 고리가 없다


def test_trails_are_shared_rings_of_reasonable_length(monkeypatch):
    monkeypatch.setattr(catalog, "TRAIL_THRESHOLD", 0.1)
    a, b = _make_user("trail-a"), _make_user("trail-b")
    res = _trails(a)
    assert res["trails"] and res["pending"] == 0
    assert [t["trail_id"] for t in res["trails"]] == [t["trail_id"] for t in _trails(b)["trails"]]
    for t in res["trails"]:
        assert t["polyline"][0] == t["polyline"][-1]
        assert catalog.TRAIL_MIN_M * 0.6 <= t["length_m"] <= catalog.TRAIL_MAX_M * 1.4
        # 바로 되돌아 나오는 꼬리가 없다
        assert all(p != q for p, q in zip(t["polyline"], t["polyline"][2:]))
        assert all("kind" not in e for e in t["events"])                            # 내용은 숨긴다


def test_walk_starts_only_near_a_trail_and_progress_is_per_user(env, monkeypatch):
    monkeypatch.setattr(catalog, "TRAIL_THRESHOLD", 0.1)
    a, b = _make_user("trail-walker"), _make_user("trail-other")
    trail = _trails(a)["trails"][0]
    lat, lng = trail["polyline"][0]
    far = client.post(f"/api/game/walk/{a}/start",
                      json={"lat": lat + 0.01, "lng": lng, "trail_id": trail["trail_id"]})
    assert far.status_code == 400

    r = client.post(f"/api/game/walk/{a}/start", json={"lat": lat, "lng": lng, "trail_id": trail["trail_id"]}).json()
    sid, route_id = r["session"]["session_id"], r["route"]["route_id"]
    # 조금 걷고 마치면 길이 남아 있고, 다시 들어가면 같은 코스를 이어 간다
    client.post(f"/api/game/walk/{a}/end", json={"session_id": sid})
    assert trail["trail_id"] in [t["trail_id"] for t in _trails(a)["trails"]]
    r = client.post(f"/api/game/walk/{a}/start", json={"lat": lat, "lng": lng, "trail_id": trail["trail_id"]}).json()
    assert r["route"]["route_id"] == route_id
    sid = r["session"]["session_id"]
    assert r["route"]["trail_id"] == trail["trail_id"] and r["session"]["route_id"] == route_id

    # 산책로를 따라 초속 1.25m 로 한 바퀴 넘게
    poly, at, gained = trail["polyline"], 0.0, 0
    while at < trail["length_m"] * 1.3:
        at += 25
        env.advance(20)
        p = walk._point_at(poly, at % trail["length_m"])
        t = client.post(f"/api/game/walk/{a}/tick", json={"session_id": sid, "lat": p[0], "lng": p[1]}).json()
        gained += t["exp_gained"]
    walking = next(t for t in _trails(a)["trails"] if t["trail_id"] == trail["trail_id"])   # 걷는 중엔 보인다
    assert all(e["done"] for e in walking["events"])
    end = client.post(f"/api/game/walk/{a}/end", json={"session_id": sid}).json()["session"]
    assert gained > 0
    # 배수는 한 바퀴(1.1배)까지만
    assert trail["length_m"] * 0.8 <= end["on_route_m"] <= trail["length_m"] * catalog.WALK_ROUTE_BONUS_LAPS + 1

    # 다 걸은 길은 내 지도에서만 사라지고 다시 시작할 수 없다
    assert trail["trail_id"] not in [t["trail_id"] for t in _trails(a)["trails"]]
    other = next(t for t in _trails(b)["trails"] if t["trail_id"] == trail["trail_id"])
    assert not any(e["done"] for e in other["events"])
    again = client.post(f"/api/game/walk/{a}/start", json={"lat": lat, "lng": lng, "trail_id": trail["trail_id"]})
    assert again.status_code == 409


def test_yesterdays_trail_cannot_be_started():
    uid = _make_user("trail-late")
    s = get_session()
    if not s.get(Trail, "t:2020-01-01:1:1"):
        s.add(Trail(trail_id="t:2020-01-01:1:1", slot="2020-01-01", lat=LAT, lng=LNG, length_m=800,
                    polyline_json=f"[[{LAT},{LNG}],[{LAT + 0.001},{LNG}],[{LAT},{LNG}]]", events_json="[]"))
        s.commit()
    s.close()
    r = client.post(f"/api/game/walk/{uid}/start", json={"lat": LAT, "lng": LNG, "trail_id": "t:2020-01-01:1:1"})
    assert r.status_code == 404


def test_sponsored_place_shows_its_photo(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from app.game import ad_photos
    monkeypatch.setattr(ad_photos, "PHOTO_DIR", tmp_path)
    uid, lat, lng, admin = _make_user("ad-photo"), LAT + 2.0, LNG, {"x-admin-key": "test-admin"}
    spot_id = client.post("/api/game/sponsored", headers=admin, json={
        "lat": lat, "lng": lng, "sponsor": "동네카페", "title": "카페 앞 간식"}).json()["spot_id"][2:]
    ad = lambda: next(s for s in client.get(f"/api/game/spots/{uid}", params={"lat": lat, "lng": lng}).json()["spots"]
                      if s["kind"] == "sponsored")
    assert ad()["sponsor"] == "동네카페" and ad()["image_url"] is None

    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), "orange").save(buf, "PNG")
    url = f"/api/game/sponsored/{spot_id}/photo"
    assert client.post(url, files={"image": buf.getvalue()}).status_code == 403
    assert client.post(url, headers=admin, files={"image": b"not an image"}).status_code == 400
    assert client.post("/api/game/sponsored/999999/photo", headers=admin, files={"image": buf.getvalue()}).status_code == 404
    assert client.post(url, headers=admin, files={"image": buf.getvalue()},
                       data={"credit": "홍길동 / CC BY 4.0"}).status_code == 200
    assert ad()["image_credit"] == "홍길동 / CC BY 4.0"
    photo = client.get(ad()["image_url"])
    assert photo.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(photo.content)).size) == ad_photos.MAX_SIDE


def test_trail_waits_until_all_road_data_arrives(monkeypatch):
    monkeypatch.setattr(catalog, "TRAIL_THRESHOLD", 0.1)
    uid, lat, lng = _make_user("trail-partial"), LAT - 1.0, LNG - 1.0
    monkeypatch.setattr(osm, "get_tiles", lambda session, tiles, fetch="none":
                        {t: w for t, w in list(_grid_fetch(tiles).items())[:1]})      # 일부 타일만 도착
    res = _trails(uid, lat, lng)
    assert res["trails"] == [] and res["pending"] > 0
