"""산책로 — 펄린 노이즈 값이 기준을 넘는 지역에 매일 새로 깔리는 순환 길. 모든 사용자가 같은 산책로를 본다.

지도를 TRAIL_CELL_M 칸으로 나누고 칸마다 무작위 지점 하나를 뽑는다. 그 지점의 노이즈가 기준을 넘으면
가장 가까운 보행로에서 출발해 돌아오는 산책로를 만든다. 만드는 데 길 데이터와 경로 탐색이 필요해 느리므로
지도 조회는 기다리지 않는다 — 준비된 것만 돌려주고 나머지는 백그라운드에서 만들어 trails 에 저장한다.

걷기 기록·이벤트·미니게임은 walk.py 의 코스(WalkRoute)를 그대로 쓴다. 산책로 근처에서 산책을 시작하면
그 사용자의 오늘 코스로 복사된다(이벤트 진행은 사람마다 따로).
"""
import json
import logging
import math
import random
import threading
import zlib

from sqlalchemy.orm import Session

from app.config import settings
from app.game import catalog, noise, osm, service, walk
from app.game.models import Trail, WalkRoute, WalkSession
from app.game.service import GameError
from app.utils.timeutil import today_kst

log = logging.getLogger("game.trails")

_LAT_M = 1 / 111_320
_LNG_M = 1 / (111_320 * 0.8)      # 한국 위도 기준 고정값 (칸 번호가 위치와 무관하게 같아야 한다)

_build_lock = threading.Lock()    # 산책로는 한 번에 하나씩 만든다
_inflight: set[str] = set()
_state_lock = threading.Lock()


# ── 어디에 생기는가 ──────────────────────────────────────────────────────
def _seed_point(slot: str, i: int, j: int) -> tuple[float, float] | None:
    """칸 (i, j) 안의 무작위 지점. 노이즈가 기준을 넘지 않으면 None."""
    rng = random.Random(f"trail|{slot}|{i}|{j}")
    y, x = (i + rng.random()) * catalog.TRAIL_CELL_M, (j + rng.random()) * catalog.TRAIL_CELL_M
    value = noise.fbm(zlib.crc32(f"trail|{slot}".encode()),
                      x / catalog.TRAIL_WAVELENGTH_M, y / catalog.TRAIL_WAVELENGTH_M)
    if value < catalog.TRAIL_THRESHOLD:
        return None
    return y * _LAT_M, x * _LNG_M


def seeds_around(slot: str, lat: float, lng: float, radius_m: float) -> dict[str, tuple[float, float]]:
    """반경 안에 생기는 산책로 id → 씨앗 지점."""
    c = catalog.TRAIL_CELL_M
    y, x = lat / _LAT_M, lng / _LNG_M
    out = {}
    for i in range(math.floor((y - radius_m) / c), math.floor((y + radius_m) / c) + 1):
        for j in range(math.floor((x - radius_m) / c), math.floor((x + radius_m) / c) + 1):
            p = _seed_point(slot, i, j)
            if p and osm.dist_m(lat, lng, *p) <= radius_m:
                out[f"t:{slot}:{i}:{j}"] = p
    return out


# ── 고리 모양 길 만들기 ──────────────────────────────────────────────────
def _trim_spurs(nodes: list[int]) -> list[int]:
    """막다른 길을 들어갔다 그대로 되돌아 나오는 꼬리(A-B-A)를 잘라 고리만 남긴다."""
    ring = nodes[:-1] if len(nodes) > 1 and nodes[0] == nodes[-1] else list(nodes)
    changed = True
    while changed and len(ring) > 2:
        changed = False
        out: list[int] = []
        for n in ring:
            if len(out) >= 2 and out[-2] == n:
                out.pop()
                changed = True
            elif not out or out[-1] != n:
                out.append(n)
        # 고리의 이음매(끝↔처음)에 걸친 꼬리
        while len(out) > 2 and (out[0] == out[-1] or out[1] == out[-1] or out[0] == out[-2]):
            if out[0] == out[-1]:
                out.pop()
            elif out[1] == out[-1]:
                out.pop(0)
            else:
                out.pop()
            changed = True
        ring = out
    return ring + ring[:1]


def _length(g: osm.Graph, nodes: list[int]) -> float:
    return sum(osm.dist_m(*g.pos[a], *g.pos[b]) for a, b in zip(nodes, nodes[1:]))


def _loop(g: osm.Graph, start: int, target: float, rng: random.Random, cafes: list[int]) -> list[int] | None:
    """목표 길이에 가장 가까운 고리. 카페를 지나는 고리를 먼저 찾고, 없으면 카페 없이 찾는다."""
    la, lo = g.pos[start]
    for stops in ([cafes, []] if cafes else [[]]):
        best, best_gap = None, float("inf")
        t0 = rng.uniform(0, 360)
        for theta in (t0 + 60 * k for k in range(6)):
            for frac in (0.14, 0.18, 0.22, 0.27, 0.32, 0.38):
                fill = [g.nearest(*walk._offset(la, lo, target * frac, theta + turn))[0] for turn in (0, 70)]
                tour = walk._tour(g, [start] + walk._ordered(g, start, stops + fill) + [start])
                if not tour:
                    continue
                ring = _trim_spurs(tour[0])
                gap = abs(_length(g, ring) - target)
                if len(ring) > 3 and gap < best_gap:
                    best, best_gap = ring, gap
            if best_gap <= target * 0.08:
                break
        if best and best_gap <= target * catalog.TRAIL_LENGTH_TOLERANCE:
            return best
    return None


def _build(session: Session, trail_id: str, seed: tuple[float, float]) -> Trail:
    """산책로 하나를 만들어 저장한다. 길이 없는 곳이면 polyline 없이 저장해 다시 시도하지 않는다."""
    slot = trail_id.split(":")[1]
    rng = random.Random(f"build|{trail_id}")
    target = rng.uniform(catalog.TRAIL_MIN_M, catalog.TRAIL_MAX_M)
    row = Trail(trail_id=trail_id, slot=slot, lat=seed[0], lng=seed[1])

    tiles = osm.get_tiles(session, osm.tiles_around(*seed, target / 2), fetch="sync")
    g = osm.build_graph(tiles.values())
    start, away = g.nearest(*seed)
    if start is not None and away <= catalog.WALK_START_SNAP_M:
        near = []
        for s in sorted(service._active_sponsored(session), key=lambda s: s.id):
            if osm.dist_m(*seed, s.lat, s.lng) <= target * catalog.WALK_CAFE_REACH:
                node, dn = g.nearest(s.lat, s.lng)
                if node is not None and node != start and dn <= catalog.WALK_CAFE_SNAP_M:
                    near.append(node)
        rng.shuffle(near)
        ring = _loop(g, start, target, rng, near[:settings.game_route_cafes])
        if ring:
            poly = [[*g.pos[n]] for n in ring]
            row.length_m = round(_length(g, ring), 1)
            row.polyline_json = json.dumps(poly, separators=(",", ":"))
            row.events_json = json.dumps(walk._place_events(poly, row.length_m, rng), ensure_ascii=False)
    session.add(row)
    session.flush()
    return row


def _build_missing(todo: dict[str, tuple[float, float]]) -> None:
    from app.db.sql_store import get_session   # 순환 import 방지
    try:
        with _build_lock:
            for trail_id, seed in todo.items():
                session = get_session()
                try:
                    if session.get(Trail, trail_id):
                        continue
                    tiles = osm.tiles_around(*seed, catalog.TRAIL_MAX_M / 2)
                    if len(osm.get_tiles(session, tiles, fetch="sync")) < len(tiles):
                        continue        # 길 데이터를 다 못 받았다 — 저장하지 않고 다음 조회 때 다시 시도
                    _build(session, trail_id, seed)
                    session.commit()
                except Exception:       # 하나가 실패해도 나머지는 만든다
                    session.rollback()
                    log.exception("산책로 생성 실패 %s", trail_id)
                finally:
                    session.close()
    finally:
        with _state_lock:
            _inflight.difference_update(todo)


def _ensure(todo: dict[str, tuple[float, float]]) -> None:
    if not settings.game_osm_enabled:
        return
    with _state_lock:
        todo = {k: v for k, v in todo.items() if k not in _inflight}
        _inflight.update(todo)
    if todo:
        threading.Thread(target=_build_missing, args=(todo,), daemon=True, name="trail-build").start()


# ── 조회 · 산책 시작 ─────────────────────────────────────────────────────
def _user_route(session: Session, user_id: str, trail_id: str) -> WalkRoute | None:
    return session.query(WalkRoute).filter_by(user_id=user_id, trail_id=trail_id, date=today_kst()).first()


def nearby_trails(session: Session, user_id: str, lat: float, lng: float) -> dict:
    """주변 산책로. pending 은 아직 만드는 중인 개수 — 앱은 잠시 뒤 다시 조회하면 된다."""
    seeds = seeds_around(service.spawn_slot(), lat, lng, catalog.TRAIL_VIEW_M)
    rows = {t.trail_id: t for t in session.query(Trail).filter(Trail.trail_id.in_(list(seeds))).all()}
    missing = {k: v for k, v in seeds.items() if k not in rows}
    # 가까운 산책로부터 만든다
    _ensure(dict(sorted(missing.items(), key=lambda kv: osm.dist_m(lat, lng, *kv[1]))))

    trails = []
    for t in rows.values():
        if not t.polyline_json:
            continue
        mine = _user_route(session, user_id, t.trail_id)
        if mine and is_finished(session, mine):
            continue
        poly = json.loads(t.polyline_json)
        done = set(json.loads(mine.events_done_json or "[]")) if mine else set()
        trails.append({
            "trail_id": t.trail_id, "length_m": t.length_m, "polyline": poly,
            "distance_m": round(walk.dist_to_polyline_m(lat, lng, poly)),
            "events": [{"idx": e["idx"], "lat": e["lat"], "lng": e["lng"], "done": e["idx"] in done}
                       for e in json.loads(t.events_json or "[]")],
        })
    trails.sort(key=lambda t: t["distance_m"])
    return {"trails": trails, "pending": len(missing) if settings.game_osm_enabled else 0,
            "start_radius_m": catalog.TRAIL_START_M, "exp_multiplier": catalog.WALK_ROUTE_MULTIPLIER}


def is_finished(session: Session, route: WalkRoute) -> bool:
    """이 사용자가 오늘 다 걸은 산책로인가. 걷는 중에는 사라지지 않는다."""
    walks = session.query(WalkSession).filter_by(route_id=route.id).all()
    return (all(s.ended_at for s in walks)
            and sum(s.on_route_m or 0 for s in walks) >= route.length_m * catalog.TRAIL_DONE_RATIO)


def enter_trail(session: Session, user_id: str, trail_id: str, lat: float, lng: float) -> WalkRoute:
    """산책로 근처에 온 사용자의 오늘 코스. 이미 걷던 산책로면 이벤트 진행을 이어 간다."""
    t = session.get(Trail, trail_id)
    if not t or not t.polyline_json or t.slot != service.spawn_slot():
        raise GameError("지금은 없는 산책로예요.", 404)
    poly = json.loads(t.polyline_json)
    if walk.dist_to_polyline_m(lat, lng, poly) > catalog.TRAIL_START_M + catalog.TRAIL_START_SLACK_M:
        raise GameError("산책로에 조금 더 가까이 가야 해요.")
    route = _user_route(session, user_id, trail_id)
    if route:
        if is_finished(session, route):
            raise GameError("오늘 이미 걸은 산책로예요.", 409)
        return route
    cafes = [{"spot_id": f"s:{s.id}", "title": s.title, "sponsor": s.sponsor, "lat": s.lat, "lng": s.lng,
              "item_id": s.item_id} for s in service._active_sponsored(session)
             if walk.dist_to_polyline_m(s.lat, s.lng, poly) <= settings.game_claim_radius_m]
    route = WalkRoute(user_id=user_id, trail_id=trail_id, date=today_kst(), start_lat=lat, start_lng=lng,
                      target_m=t.length_m, length_m=t.length_m, polyline_json=t.polyline_json,
                      cafes_json=json.dumps(cafes, ensure_ascii=False), events_json=t.events_json,
                      events_done_json="[]")
    session.add(route)
    session.flush()
    return route
