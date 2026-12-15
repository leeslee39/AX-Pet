"""길 위 핀 · 산책 코스 · 산책 세션 · 광고 스팟 하루 1회 테스트.

Overpass 대신 100m 간격 격자 도로를 만들어 넣는다 (네트워크 불필요).
"""
import os
import tempfile

os.environ.setdefault("SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "game_walk_test.db"))
os.environ.setdefault("GAME_ADMIN_KEY", "test-admin")

from datetime import date, datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api import routes_game  # noqa: E402
from app.db.sql_store import get_session, init_db, User  # noqa: E402
from app.game import catalog, osm, service, walk  # noqa: E402
from app.game.models import Pet, SponsoredSpot  # noqa: E402

init_db()
app = FastAPI()
app.include_router(routes_game.router, prefix="/api/game")
client = TestClient(app)

# 다른 테스트 파일(서울시청)과 겹치지 않는 가상의 위치
LAT, LNG = 35.1000, 128.9000
STEP_LAT = 100 / 111_320                      # 격자 간격 100m
STEP_LNG = 100 / (111_320 * 0.8182)           # cos(35.1°)
ADMIN = {"x-admin-key": "test-admin"}


def _grid_fetch(tiles):
    """요청 영역 전체를 100m 격자 도로로 채운다. 노드 id 는 격자 좌표에서 만든다."""
    rect = osm._rect(tiles)
    s = min(osm.tile_bounds(*t)[0] for t in rect)
    w = min(osm.tile_bounds(*t)[1] for t in rect)
    n = max(osm.tile_bounds(*t)[2] for t in rect)
    e = max(osm.tile_bounds(*t)[3] for t in rect)
    i0, i1 = int(s / STEP_LAT) + 1, int(n / STEP_LAT)
    j0, j1 = int(w / STEP_LNG) + 1, int(e / STEP_LNG)
    nid = lambda i, j: i * 1_000_000 + j
    pt = lambda i, j: {"lat": i * STEP_LAT, "lon": j * STEP_LNG}
    elements = []
    for i in range(i0, i1 + 1):     # 동서 방향 길
        elements.append({"type": "way", "id": 10_000_000 + i, "tags": {"highway": "footway"},
                         "nodes": [nid(i, j) for j in range(j0, j1 + 1)],
                         "geometry": [pt(i, j) for j in range(j0, j1 + 1)]})
    for j in range(j0, j1 + 1):     # 남북 방향 길
        elements.append({"type": "way", "id": 20_000_000 + j, "tags": {"highway": "residential"},
                         "nodes": [nid(i, j) for i in range(i0, i1 + 1)],
                         "geometry": [pt(i, j) for i in range(i0, i1 + 1)]})
    return osm.split_ways(elements, rect)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 7, 10, 0, 0)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(routes_game, "_load_server_persona", lambda uid: None)
    monkeypatch.setattr(routes_game.settings, "game_admin_key", "test-admin")   # 다른 테스트가 설정을 먼저 불러와도 같게
    monkeypatch.setattr(routes_game, "trace_event", lambda *a, **k: None)
    monkeypatch.setattr(routes_game.settings, "game_osm_enabled", True)
    monkeypatch.setattr(osm, "_fetch_area", _grid_fetch)
    monkeypatch.setattr(osm, "_async_enabled", False)   # 스레드가 테스트 밖으로 새지 않게
    clock = Clock()
    monkeypatch.setattr(walk, "now_kst", clock)
    return clock


def _make_user(uid: str, hatch: bool = True) -> str:
    s = get_session()
    if not s.get(User, uid):
        s.add(User(user_id=uid, name="테스트"))
        s.commit()
    s.close()
    if hatch:
        client.post(f"/api/game/hatch/{uid}")
    return uid


def _warm(lat=LAT, lng=LNG, radius=1500):
    s = get_session()
    osm.get_tiles(s, osm.tiles_around(lat, lng, radius), fetch="sync")
    s.close()


def _on_grid(lat, lng, tol_m=2.0):
    off_lat = abs(lat / STEP_LAT - round(lat / STEP_LAT)) * 100
    off_lng = abs(lng / STEP_LNG - round(lng / STEP_LNG)) * 100
    return min(off_lat, off_lng) <= tol_m


def _pet(uid):
    s = get_session()
    p = s.get(Pet, uid)
    out = (p.level, p.exp, p.affinity)
    s.close()
    return out


def _total_exp(level, exp):
    return sum(catalog.exp_to_next(lv) for lv in range(1, level)) + exp


# ── 길 위 핀 ─────────────────────────────────────────────────────────────
def _random_spots(uid, lat=LAT, lng=LNG):
    spots = client.get(f"/api/game/spots/{uid}", params={"lat": lat, "lng": lng}).json()["spots"]
    return [s for s in spots if s["kind"] == "random"]


def test_noise_threshold_picks_about_a_tenth_and_changes_by_slot():
    n = 120
    def above(slot, limit):
        return {(i, j) for i in range(n) for j in range(n) if service.spawn_value(slot, 70_000 + i, 140_000 + j) >= limit}
    day1 = above("2026-12-07", catalog.SPAWN_THRESHOLD)
    day2 = above("2026-12-08", catalog.SPAWN_THRESHOLD)
    assert 0.05 < len(day1) / n ** 2 < 0.18 and 0.05 < len(day2) / n ** 2 < 0.18
    assert len(day1 & day2) < 0.5 * len(day1)                       # 날이 바뀌면 자리가 바뀐다
    rare = above("2026-12-07", catalog.SPAWN_RARE_THRESHOLD)
    assert 0 < len(rare) < 0.03 * n ** 2 and rare <= day1           # 좋은 간식은 덩어리 안쪽에만
    # 덩어리로 나온다: 기준을 넘은 표본 대부분은 이웃도 기준을 넘는다
    clustered = sum(1 for (i, j) in day1 if {(i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)} & day1)
    assert clustered > 0.8 * len(day1)
    # 기준 미만 표본은 간식이 아니다 / 넘으면 표에 맞는 아이템
    i, j = next(iter(rare))
    spot = service._spawn_spot("2026-12-07", 70_000 + i, 140_000 + j)
    assert spot["rare"] and spot["item_id"] in {t[0] for t in catalog.RARE_SPOT_TABLE}
    lo = next((a, b) for a in range(n) for b in range(n) if (a, b) not in day1)
    assert service._spawn_spot("2026-12-07", 70_000 + lo[0], 140_000 + lo[1]) is None


def test_pins_appear_anywhere_even_before_roads_are_cached(monkeypatch):
    monkeypatch.setattr(catalog, "SPAWN_THRESHOLD", -9)
    uid = _make_user("road-cold")
    far_lat, far_lng = LAT + 0.5, LNG + 0.5          # 아무도 가 본 적 없는 지역
    s = get_session()
    assert osm.get_tiles(s, osm.tiles_around(far_lat, far_lng, 500)) == {}
    s.close()
    spots = _random_spots(uid, far_lat, far_lng)
    assert len(spots) > 100 and not any(sp["on_road"] for sp in spots)


def test_pins_sit_on_roads_and_everyone_sees_the_same(monkeypatch):
    monkeypatch.setattr(catalog, "SPAWN_THRESHOLD", -9)
    a_user, b_user = _make_user("road-user-a"), _make_user("road-user-b")
    _warm()
    a, a2, b = _random_spots(a_user), _random_spots(a_user), _random_spots(b_user)
    key = lambda spots: [(s["spot_id"], s["lat"], s["lng"], s["item_id"]) for s in spots]
    assert key(a) == key(a2) == key(b)                # 같은 날에는 누구에게나 같은 자리
    assert len(a) > 50 and all(s["on_road"] and _on_grid(s["lat"], s["lng"]) for s in a)
    for x in a:                                       # 한 점에 겹쳐 생기지 않는다
        assert not any(y is not x and osm.dist_m(x["lat"], x["lng"], y["lat"], y["lng"]) < catalog.SPAWN_MIN_GAP_M
                       for y in a)


def test_shared_pin_goes_to_whoever_gets_there_first(monkeypatch):
    monkeypatch.setattr(catalog, "SPAWN_THRESHOLD", -9)
    first, second = _make_user("road-claim-a"), _make_user("road-claim-b")
    _warm()
    one, two = _random_spots(first)[:2]
    body = {"spot_id": one["spot_id"], "lat": one["lat"], "lng": one["lng"]}
    assert client.post(f"/api/game/spots/{first}/claim", json=body).status_code == 200
    late = client.post(f"/api/game/spots/{second}/claim", json=body)
    assert late.status_code == 409 and "먼저" in late.json()["detail"]
    assert client.post(f"/api/game/spots/{first}/claim", json=body).status_code == 409
    assert one["spot_id"] not in [s["spot_id"] for s in _random_spots(second)]   # 남의 지도에서도 사라진다

    # 길 정보가 오기 전에 받은 목록의 좌표(표본 위치)로도 받을 수 있다
    _, slot, i, j = two["spot_id"].split(":")
    raw = service._spawn_spot(slot, int(i), int(j))
    assert raw["item_id"] == two["item_id"] and not raw["on_road"]
    r = client.post(f"/api/game/spots/{second}/claim",
                    json={"spot_id": two["spot_id"], "lat": raw["lat"], "lng": raw["lng"]})
    assert r.status_code == 200

    # 지난 시간대의 간식, 기준 미만 자리의 가짜 id 는 거부
    assert client.post(f"/api/game/spots/{first}/claim",
                       json={"spot_id": f"n:2000-01-01:{i}:{j}", "lat": raw["lat"], "lng": raw["lng"]}).status_code == 400
    monkeypatch.setattr(catalog, "SPAWN_THRESHOLD", 9)
    assert client.post(f"/api/game/spots/{first}/claim",
                       json={"spot_id": two["spot_id"], "lat": raw["lat"], "lng": raw["lng"]}).status_code == 400


# ── 광고 스팟 ────────────────────────────────────────────────────────────
def _add_cafe(lat, lng, name):
    r = client.post("/api/game/sponsored", headers=ADMIN, json={
        "lat": lat, "lng": lng, "sponsor": name, "title": f"{name} 앞 간식", "bonus_exp": 30})
    assert r.status_code == 200
    return r.json()["spot_id"]


def test_sponsored_spot_once_per_day_and_stats(monkeypatch):
    uid = _make_user("ad-daily")
    lat, lng = LAT + 0.3, LNG + 0.3
    spot_id = _add_cafe(lat, lng, "하루카페")
    body = {"spot_id": spot_id, "lat": lat, "lng": lng}
    assert client.post(f"/api/game/spots/{uid}/claim", json=body).status_code == 200
    assert client.post(f"/api/game/spots/{uid}/claim", json=body).status_code == 409
    ids = [s["spot_id"] for s in client.get(f"/api/game/spots/{uid}", params={"lat": lat, "lng": lng}).json()["spots"]]
    assert spot_id not in ids

    tomorrow = service.today_kst() + timedelta(days=1)
    monkeypatch.setattr(service, "today_kst", lambda: tomorrow)
    ids = [s["spot_id"] for s in client.get(f"/api/game/spots/{uid}", params={"lat": lat, "lng": lng}).json()["spots"]]
    assert spot_id in ids
    assert client.post(f"/api/game/spots/{uid}/claim", json=body).status_code == 200

    assert client.get("/api/game/sponsored/stats").status_code == 403
    stats = client.get("/api/game/sponsored/stats", headers=ADMIN).json()["spots"]
    mine = next(s for s in stats if s["spot_id"] == spot_id)
    assert mine["visits_total"] == 2 and mine["unique_visitors"] == 1 and mine["visits_today"] == 1


# ── 산책 코스 ────────────────────────────────────────────────────────────
def _route(uid, lat=LAT, lng=LNG, **body):
    r = client.post(f"/api/game/walk/{uid}/route", json={"lat": lat, "lng": lng, **body})
    assert r.status_code == 200, r.text
    return r.json()["route"]


def test_route_is_a_loop_of_about_the_target_length():
    uid = _make_user("route-plain")
    lat, lng = LAT - 0.2, LNG - 0.2            # 광고 스팟이 없는 곳
    route = _route(uid, lat, lng, target_m=2000)
    poly = route["polyline"]
    assert poly[0] == poly[-1]
    assert 2000 * 0.75 <= route["length_m"] <= 2000 * 1.35
    assert all(_on_grid(p[0], p[1]) for p in poly)
    assert route["cafes"] == []
    assert service.haversine_m(lat, lng, poly[0][0], poly[0][1]) < 80
    # 길 위 이벤트: WALK_EVENT_EVERY_M 마다 하나꼴, 내용은 숨긴다
    assert len(route["events"]) == round(route["length_m"] / catalog.WALK_EVENT_EVERY_M)
    assert all(set(e) == {"idx", "lat", "lng", "done"} and not e["done"] for e in route["events"])
    got = client.get(f"/api/game/walk/{uid}/route").json()
    assert got["route"]["route_id"] == route["route_id"]


def test_route_passes_sponsored_cafes_within_reach():
    uid = _make_user("route-cafe")
    lat, lng = LAT - 0.4, LNG - 0.4
    near_a = _add_cafe(lat + 3 * STEP_LAT, lng + 2 * STEP_LNG, "가까운카페A")
    near_b = _add_cafe(lat - 2 * STEP_LAT, lng + 4 * STEP_LNG, "가까운카페B")
    far = _add_cafe(lat + 30 * STEP_LAT, lng, "먼카페")          # 3km — 2km 코스에는 못 넣는다
    route = _route(uid, lat, lng, target_m=2000, cafes=3)
    ids = {c["spot_id"] for c in route["cafes"]}
    assert ids == {near_a, near_b} and far not in ids
    assert route["cafes_requested"] == 3
    for cafe in route["cafes"]:
        assert walk.dist_to_polyline_m(cafe["lat"], cafe["lng"], route["polyline"]) <= 60   # 수령 반경 안
    assert 2000 * 0.75 <= route["length_m"] <= 2000 * 1.35
    stats = client.get("/api/game/sponsored/stats", headers=ADMIN).json()["spots"]
    assert next(s for s in stats if s["spot_id"] == near_a)["routes_included"] == 1


def test_route_without_road_data_fails_cleanly(monkeypatch):
    uid = _make_user("route-nodata")

    def boom(tiles):
        raise RuntimeError("overpass down")
    monkeypatch.setattr(osm, "_fetch_area", boom)
    r = client.post(f"/api/game/walk/{uid}/route", json={"lat": LAT + 0.7, "lng": LNG + 0.7})
    assert r.status_code == 503


# ── 산책 세션 ────────────────────────────────────────────────────────────
def _walk_along(uid, sid, points, clock, seconds=20):
    out = []
    for lat, lng in points:
        clock.advance(seconds)
        r = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": sid, "lat": lat, "lng": lng})
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def _densify(poly, step_m=20):
    pts = []
    for a, b in zip(poly, poly[1:]):
        n = max(1, int(osm.dist_m(a[0], a[1], b[0], b[1]) // step_m))
        pts += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1)]
    return pts


def test_walking_the_route_gives_5x_exp_affinity_and_events(env):
    uid = _make_user("walk-route")
    lat, lng = LAT - 0.6, LNG - 0.6
    route = _route(uid, lat, lng, target_m=1500)
    poly = route["polyline"]
    before = _pet(uid)
    start = client.post(f"/api/game/walk/{uid}/start",
                        json={"lat": poly[0][0], "lng": poly[0][1], "route_id": route["route_id"]}).json()
    sid = start["session"]["session_id"]
    ticks = _walk_along(uid, sid, _densify(poly), env)       # 20m / 20초 = 시속 3.6km
    assert all(t["skipped"] is None and t["on_route"] for t in ticks)

    events = [e for t in ticks for e in t["events"]]
    assert len(events) == len(route["events"])                # 지점마다 한 번씩 발동
    assert any(e["type"] == "minigame" for e in events)       # 그중 하나 이상은 미니게임
    games = [g for t in ticks for g in t["games"]]            # 걷다가 서버가 판정한 게임 결과
    event_exp = sum(e["exp"] for e in events) + sum(g["exp"] for g in games)
    event_aff = sum(e["affinity"] for e in events) + sum(g["affinity"] for g in games)

    end = client.post(f"/api/game/walk/{uid}/end", json={"session_id": sid, "steps": 2000}).json()
    sess = end["session"]
    assert abs(sess["dist_m"] - route["length_m"]) < 5
    assert abs(sess["on_route_m"] - route["length_m"]) < 5
    minutes = sess["walk_min"]
    assert abs(minutes - len(ticks) * 20 / 60) < 0.1          # 틱마다 20초씩 걸었다
    expected = minutes * catalog.WALK_EXP_PER_MIN * catalog.WALK_ROUTE_MULTIPLIER
    assert abs(sess["exp"] - expected) <= 2
    assert sess["affinity"] == min(catalog.WALK_AFFINITY_DAILY_CAP, int(minutes * 60 // catalog.WALK_AFFINITY_EVERY_S))
    assert abs(sum(t["satiety_change"] for t in ticks) + minutes * catalog.WALK_SATIETY_PER_MIN) < 0.1
    assert sess["rates"] == {"exp_per_min": 2, "route_multiplier": 5, "affinity_per_min": 0.2, "satiety_per_min": -0.5}
    assert sess["suspicious"] is False

    after = _pet(uid)
    assert _total_exp(after[0], after[1]) - _total_exp(before[0], before[1]) == sess["exp"] + event_exp
    assert after[2] - before[2] == sess["affinity"] + event_aff
    assert all(e["done"] for e in end["route"]["events"])
    if any(e["item_id"] for e in events + games):
        assert end["inventory"]

    # 같은 코스를 한 번 더 돌면 배수는 이미 소진 — 기본 경험치만
    start2 = client.post(f"/api/game/walk/{uid}/start",
                         json={"lat": poly[0][0], "lng": poly[0][1], "route_id": route["route_id"]}).json()
    sid2 = start2["session"]["session_id"]
    ticks2 = _walk_along(uid, sid2, _densify(poly), env)
    assert not any(e for t in ticks2 for e in t["events"])
    s2 = client.post(f"/api/game/walk/{uid}/end", json={"session_id": sid2}).json()["session"]
    bonus_left = route["length_m"] * (catalog.WALK_ROUTE_BONUS_LAPS - 1)
    bonus_frac = bonus_left / route["length_m"]
    expected2 = s2["walk_min"] * catalog.WALK_EXP_PER_MIN * (1 + bonus_frac * (catalog.WALK_ROUTE_MULTIPLIER - 1))
    assert abs(s2["exp"] - expected2) <= 3


# ── 미니게임 ─────────────────────────────────────────────────────────────
def _walk_until_game(uid, where, only, monkeypatch, env, step_m=20, seconds=20):
    """only 게임만 나오게 하고 코스를 걸어 첫 미니게임 제안까지 간다. (제안, 남은 점들, 세션 id)"""
    monkeypatch.setattr(catalog, "MINIGAMES", [catalog.MINIGAME_BY_ID[only]])
    route = _route(uid, *where, target_m=1500)
    poly = route["polyline"]
    sid = client.post(f"/api/game/walk/{uid}/start",
                      json={"lat": poly[0][0], "lng": poly[0][1], "route_id": route["route_id"]}
                      ).json()["session"]["session_id"]
    pts = _densify(poly, step_m)
    for i, (lat, lng) in enumerate(pts):
        env.advance(seconds)
        t = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": sid, "lat": lat, "lng": lng}).json()
        offers = [e for e in t["events"] if e["type"] == "minigame"]
        if offers:
            return offers[0], pts[i + 1:], sid
    raise AssertionError("미니게임이 나오지 않았다")


def _berries(uid):
    inv = client.get(f"/api/game/state/{uid}").json()["inventory"]
    return {i["item_id"]: i["qty"] for i in inv}.get("snack_berry", 0)


def test_race_game_is_judged_from_walking_speed(env, monkeypatch):
    uid = _make_user("game-race")
    offer, rest, sid = _walk_until_game(uid, (LAT - 1.2, LNG - 1.2), "race", monkeypatch, env)
    assert offer["game"] == "race" and offer["mode"] == "pace" and offer["distance_m"] == 100
    assert "말랑" in offer["message"] or "{pet}" not in offer["message"]
    before, berries = _pet(uid), _berries(uid)
    results = []
    for lat, lng in rest[:8]:                       # 20m 를 8초에 — 시속 9km 로 빠르게
        env.advance(8)
        t = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": sid, "lat": lat, "lng": lng}).json()
        if not t["games"]:
            assert t["game_progress"]["game"] == "race" and t["game_progress"]["remaining_m"] > 0
        results += t["games"]
        if results:
            break
    (res,) = results
    assert res["reason"] == "done" and res["stars"] == 3 and res["elapsed_s"] <= 45
    assert (res["exp"], res["affinity"], res["item_id"]) == (50, 3, "snack_berry")
    assert _berries(uid) == berries + 1
    assert _pet(uid)[2] >= before[2] + 3
    # 서버 판정 게임은 끝난 뒤 다시 보고할 수 없다
    assert client.post(f"/api/game/walk/{uid}/game/finish", json={"play_id": res["play_id"]}).status_code == 409


def test_seek_game_ends_when_the_hiding_spot_is_reached(env, monkeypatch):
    uid = _make_user("game-seek")
    offer, rest, sid = _walk_until_game(uid, (LAT - 1.3, LNG - 1.3), "seek", monkeypatch, env)
    assert offer["game"] == "seek" and "seek" not in offer and "target_lat" not in offer   # 숨은 곳은 알려주지 않는다
    results, hints = [], []
    for lat, lng in rest[:12]:                      # 20m / 10초
        env.advance(10)
        t = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": sid, "lat": lat, "lng": lng}).json()
        if t["game_progress"]:
            hints.append(t["game_progress"]["distance_m"])
        results += t["games"]
        if results:
            break
    (res,) = results
    assert res["reason"] == "done" and res["stars"] >= 2          # 60~120m 앞 → 30~60초
    assert hints == sorted(hints, reverse=True)                   # 다가갈수록 남은 거리가 준다


def test_client_game_reports_stars_with_time_checks(env, monkeypatch):
    uid = _make_user("game-fetch")
    offer, rest, sid = _walk_until_game(uid, (LAT - 1.4, LNG - 1.4), "fetch", monkeypatch, env)
    assert offer["mode"] == "client" and offer["needs_stop"] is True and offer["min_s"] == 5
    pid = offer["play_id"]
    finish = lambda **b: client.post(f"/api/game/walk/{uid}/game/finish", json={"play_id": pid, **b})
    assert finish(score=3).status_code == 400                     # 5초도 안 지났다
    assert finish(score=7).status_code == 422                     # 별은 0~3
    env.advance(12)
    before = _pet(uid)
    r = finish(score=2)
    assert r.status_code == 200
    res = r.json()["result"]
    assert (res["stars"], res["reason"], res["exp"], res["affinity"], res["item_id"]) == (2, "done", 30, 2, None)
    after = r.json()["pet"]
    assert after["affinity"] == before[2] + 2
    assert finish(score=3).status_code == 409
    assert client.post(f"/api/game/walk/game-race/game/finish", json={"play_id": pid}).status_code in (404, 409)


def test_unfinished_game_times_out_without_reward(env, monkeypatch):
    uid = _make_user("game-timeout")
    offer, rest, sid = _walk_until_game(uid, (LAT - 1.5, LNG - 1.5), "catch", monkeypatch, env)
    before = _pet(uid)
    results = []
    ticks = offer["limit_s"] // 20 + 1
    assert len(rest) >= ticks
    for lat, lng in rest[:ticks]:                   # 응답하지 않고 제한 시간이 넘게 계속 걷는다
        env.advance(20)
        t = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": sid, "lat": lat, "lng": lng}).json()
        results += t["games"]
    assert [(r["reason"], r["stars"], r["exp"]) for r in results] == [("timeout", 0, 0)]
    assert _pet(uid)[2] - before[2] <= 1            # 걷기로 오른 친밀도뿐


def test_walking_off_route_gives_base_exp_only(env):
    uid = _make_user("walk-free")
    lat, lng = LAT - 0.8, LNG - 0.8
    sid = client.post(f"/api/game/walk/{uid}/start", json={"lat": lat, "lng": lng}).json()["session"]["session_id"]
    pts = [(lat + i * 20 / 111_320, lng) for i in range(1, 53)]          # 북쪽으로 약 1.04km
    ticks = _walk_along(uid, sid, pts, env)
    assert not any(t["on_route"] for t in ticks)
    s = client.post(f"/api/game/walk/{uid}/end", json={"session_id": sid}).json()["session"]
    assert abs(s["dist_m"] - 1040) < 5
    # 52 × 20초 = 17.3분 → 경험치 34, 친밀도 3 (5분마다 1)
    assert s["exp"] == 34 and s["affinity"] == 3 and s["on_route_m"] == 0 and abs(s["walk_min"] - 17.3) < 0.1
    assert abs(sum(t["satiety_change"] for t in ticks) + 17.3 * catalog.WALK_SATIETY_PER_MIN) < 0.1


def test_vehicle_gap_and_jitter_are_not_credited(env):
    uid = _make_user("walk-cheat")
    lat, lng = LAT - 0.9, LNG - 0.9
    sid = client.post(f"/api/game/walk/{uid}/start", json={"lat": lat, "lng": lng}).json()["session"]["session_id"]
    tick = lambda la, lo: client.post(f"/api/game/walk/{uid}/tick",
                                      json={"session_id": sid, "lat": la, "lng": lo}).json()
    env.advance(20)
    assert tick(lat + 3 / 111_320, lng)["skipped"] == "still"            # 3m 떨림
    env.advance(20)
    assert tick(lat + 400 / 111_320, lng)["skipped"] == "too_fast"       # 40초에 400m = 시속 36km
    env.advance(600)
    assert tick(lat + 900 / 111_320, lng)["skipped"] == "gap"            # 10분 끊김
    env.advance(20)
    ok = tick(lat + 920 / 111_320, lng)                                  # 다시 정상 걸음
    assert ok["skipped"] is None and abs(ok["credited_m"] - 20) < 1
    env.advance(170)
    slow = tick(lat + 930 / 111_320, lng)                                # 170초에 10m — 걸은 시간은 20초만 인정
    assert slow["skipped"] is None
    s = client.post(f"/api/game/walk/{uid}/end", json={"session_id": sid, "steps": 3}).json()["session"]
    assert abs(s["dist_m"] - 30) < 1 and s["suspicious"] is False        # 300m 미만은 걸음 수 대조 안 함
    assert abs(s["walk_min"] * 60 - 40) < 3                              # 20초 + 10m/0.5m/s
    assert client.post(f"/api/game/walk/{uid}/tick",
                       json={"session_id": sid, "lat": lat, "lng": lng}).status_code == 409


def test_step_count_mismatch_is_flagged(env):
    uid = _make_user("walk-steps")
    lat, lng = LAT - 1.0, LNG - 1.0
    sid = client.post(f"/api/game/walk/{uid}/start", json={"lat": lat, "lng": lng}).json()["session"]["session_id"]
    _walk_along(uid, sid, [(lat + i * 20 / 111_320, lng) for i in range(1, 26)], env)   # 500m
    s = client.post(f"/api/game/walk/{uid}/end", json={"session_id": sid, "steps": 40}).json()["session"]
    assert s["suspicious"] is True


def test_starting_again_closes_the_previous_session(env):
    uid = _make_user("walk-restart")
    first = client.post(f"/api/game/walk/{uid}/start", json={"lat": LAT, "lng": LNG}).json()["session"]["session_id"]
    client.post(f"/api/game/walk/{uid}/start", json={"lat": LAT, "lng": LNG})
    r = client.post(f"/api/game/walk/{uid}/tick", json={"session_id": first, "lat": LAT, "lng": LNG})
    assert r.status_code == 409
    assert client.post(f"/api/game/walk/{uid}/start",
                       json={"lat": LAT, "lng": LNG, "route_id": 999999}).status_code == 404


def test_first_event_is_a_minigame_within_a_short_walk():
    """미니게임까지 못 가고 산책이 끝나지 않게 — 첫 이벤트는 미니게임이고 출발 뒤 금방 나온다."""
    import random
    poly = [[37.45, 127.13], [37.45, 127.13 + 1000 / 88_000]]          # 약 1km 직선
    for seed in range(20):
        ev = walk._place_events(poly, 1000, random.Random(seed))
        assert len(ev) == 5
        assert ev[0]["kind"].startswith("game:") and ev[0]["at_m"] <= 250
        assert [e["kind"].startswith("game:") for e in ev] == [True, False, True, False, True]
