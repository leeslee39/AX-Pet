"""산책 코스 생성과 산책 세션 — 걷는 동안 분당 경험치·친밀도를 주고 포만감을 깎는다. 코스 위에서는 경험치 배수.

'걸은 시간'은 실제로 이동한 구간의 시간만 센다 (서 있거나 차를 탄 시간은 0).

코스: 출발점 → (광고 카페들) → 출발점 순환. 목표 거리를 우선하고 그 안에 들어오는 카페만 경유한다.
세션: 앱이 start → tick(주기적 위치) → end 를 보낸다. 서버 시각 기준으로 속도를 검사해
       차량 이동·순간이동은 지급하지 않는다.
"""
import json
import math
import random

from sqlalchemy.orm import Session

from app.config import settings
from app.game import catalog, osm, service
from app.game.models import WalkGame, WalkRoute, WalkSession
from app.game.service import GameError
from app.utils.timeutil import now_kst, today_kst


# ── 코스 생성 ────────────────────────────────────────────────────────────
def _bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    k = math.cos(math.radians(lat1))
    return math.degrees(math.atan2((lng2 - lng1) * k, lat2 - lat1)) % 360


def _offset(lat: float, lng: float, r_m: float, bearing_deg: float) -> tuple[float, float]:
    b = math.radians(bearing_deg)
    return (lat + r_m * math.cos(b) / 111_320,
            lng + r_m * math.sin(b) / (111_320 * math.cos(math.radians(lat))))


def _tour(g: osm.Graph, anchors: list[int]) -> tuple[list[int], float] | None:
    """anchors 를 차례로 잇는 경로. 이미 지나간 길은 피해서 순환이 되게 한다."""
    used: set = set()
    path, total = [anchors[0]], 0.0
    for a, b in zip(anchors, anchors[1:]):
        if a == b:
            continue
        leg = g.shortest(a, b, used)
        if leg is None:
            return None
        nodes, meters = leg
        used.update(osm.edge_key(u, v) for u, v in zip(nodes, nodes[1:]))
        path += nodes[1:]
        total += meters
    return path, total


def _ordered(g: osm.Graph, start: int, nodes: list[int]) -> list[int]:
    """출발점 기준 방위각 순서 — 한 바퀴 도는 모양이 되게."""
    la, lo = g.pos[start]
    return sorted(nodes, key=lambda n: _bearing(la, lo, *g.pos[n]))


def generate_route(session: Session, user_id: str, lat: float, lng: float,
                   target_m: float | None = None, cafes: int | None = None) -> dict:
    target = float(min(catalog.WALK_ROUTE_MAX_M, max(catalog.WALK_ROUTE_MIN_M,
                                                      target_m or settings.game_walk_default_m)))
    want = settings.game_route_cafes if cafes is None else max(0, min(int(cafes), catalog.WALK_ROUTE_MAX_CAFES))

    tiles = osm.get_tiles(session, osm.tiles_around(lat, lng, target / 2), fetch="sync")
    if not tiles:
        raise GameError("길 정보를 아직 불러오지 못했어요. 잠시 후 다시 시도해 주세요.", 503)
    g = osm.build_graph(tiles.values())
    start, d0 = g.nearest(lat, lng)
    if start is None or d0 > catalog.WALK_START_SNAP_M:
        raise GameError("이 근처에는 걸을 수 있는 길 정보가 없어요.", 404)

    day = today_kst()
    made_today = session.query(WalkRoute).filter_by(user_id=user_id, date=day).count()
    rng = random.Random(f"{user_id}|{day.isoformat()}|route|{made_today}")

    # 닿을 수 있는 광고 카페 — 날짜·사용자 시드로 섞어 매일 다른 곳이 걸리게 한다.
    reachable = []
    for s in sorted(service._active_sponsored(session), key=lambda s: s.id):
        if service.haversine_m(lat, lng, s.lat, s.lng) > target * catalog.WALK_CAFE_REACH:
            continue
        node, dn = g.nearest(s.lat, s.lng)
        if node is not None and dn <= catalog.WALK_CAFE_SNAP_M:
            reachable.append((s, node))
    rng.shuffle(reachable)
    chosen = reachable[:want]

    # 카페만 이었을 때 너무 길면 먼 카페부터 뺀다 (목표 거리 우선).
    best = None
    while True:
        base = _tour(g, [start] + _ordered(g, start, [n for _, n in chosen]) + [start]) if chosen else None
        if chosen and (base is None or base[1] > target * catalog.WALK_ROUTE_OVER):
            chosen.remove(max(chosen, key=lambda c: service.haversine_m(lat, lng, c[0].lat, c[0].lng)))
            continue
        best = base
        break

    # 짧으면 우회 지점을 넣어 길이를 맞춘다.
    if best is None or best[1] < target * catalog.WALK_ROUTE_UNDER:
        la0, lo0 = g.pos[start]
        cafe_nodes = [n for _, n in chosen]
        if cafe_nodes:
            mean = math.degrees(math.atan2(
                sum(math.sin(math.radians(_bearing(la0, lo0, *g.pos[n]))) for n in cafe_nodes),
                sum(math.cos(math.radians(_bearing(la0, lo0, *g.pos[n]))) for n in cafe_nodes)))
            thetas = [mean + 180, mean + 130, mean + 230, mean + 90, mean + 270]
        else:
            t0 = rng.uniform(0, 360)
            thetas = [t0 + 60 * i for i in range(6)]
        done = False
        for theta in thetas:
            for frac in (0.10, 0.14, 0.18, 0.22, 0.26, 0.30, 0.34, 0.38, 0.42, 0.46, 0.50):
                r = target * frac
                fill = [g.nearest(*_offset(la0, lo0, r, theta))[0]]
                if not cafe_nodes:
                    fill.append(g.nearest(*_offset(la0, lo0, r, theta + 70))[0])
                cand = _tour(g, [start] + _ordered(g, start, cafe_nodes + fill) + [start])
                if cand and (best is None or abs(cand[1] - target) < abs(best[1] - target)):
                    best = cand
                    if abs(best[1] - target) <= target * 0.05:
                        done = True
                        break
            if done:
                break
    if best is None or best[1] < catalog.WALK_ROUTE_MIN_M * 0.5:
        raise GameError("여기서는 산책 코스를 만들지 못했어요. 조금 이동한 뒤 다시 시도해 주세요.", 404)

    nodes, length = best
    polyline = [[g.pos[n][0], g.pos[n][1]] for n in nodes]
    cafe_list = [{"spot_id": f"s:{s.id}", "title": s.title, "sponsor": s.sponsor,
                  "lat": s.lat, "lng": s.lng, "item_id": s.item_id} for s, _ in chosen]
    row = WalkRoute(user_id=user_id, date=day, start_lat=lat, start_lng=lng, target_m=target,
                    length_m=round(length, 1), polyline_json=json.dumps(polyline, separators=(",", ":")),
                    cafes_json=json.dumps(cafe_list, ensure_ascii=False),
                    events_json=json.dumps(_place_events(polyline, length, rng), ensure_ascii=False),
                    events_done_json="[]")
    session.add(row)
    session.flush()
    return {**route_to_dict(row), "cafes_requested": want}


def _point_at(poly: list, at_m: float) -> tuple[float, float]:
    """코스 시작점에서 at_m 만큼 간 지점."""
    run = 0.0
    for a, b in zip(poly, poly[1:]):
        seg = osm.dist_m(a[0], a[1], b[0], b[1])
        if seg > 0 and run + seg >= at_m:
            t = (at_m - run) / seg
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        run += seg
    return poly[-1][0], poly[-1][1]


def _place_events(poly: list, length: float, rng: random.Random) -> list[dict]:
    """코스를 같은 길이 구간으로 나눠 구간마다 이벤트 하나 — 출발·도착 근처는 비운다."""
    edge = catalog.WALK_EVENT_EDGE_M
    usable = length - 2 * edge
    if usable <= 0:
        return []
    n = max(1, round(length / catalog.WALK_EVENT_EVERY_M))
    weights = [e["weight"] for e in catalog.WALK_EVENTS]
    events = []
    for i in range(n):
        at = edge + usable * (i + 0.2 + 0.6 * rng.random()) / n
        lat, lng = _point_at(poly, at)
        kind = rng.choices(catalog.WALK_EVENTS, weights=weights)[0]
        ev = {"idx": i, "kind": kind["id"], "lat": round(lat, 6), "lng": round(lng, 6), "at_m": round(at)}
        # 몇 개 중 하나는 펫과 하는 미니게임 (이벤트가 2개 이상인 코스에는 반드시 하나)
        if n >= 2 and i % catalog.WALK_GAME_EVERY == 1:
            games = [g for g in catalog.MINIGAMES
                     if g["mode"] != "seek" or at + g["ahead_m"][1] <= length - edge / 2]
            if games:
                game = rng.choice(games)
                ev["kind"] = "game:" + game["id"]
                if game["mode"] == "seek":      # 숨는 곳은 코스 앞쪽 — 길을 벗어나게 하지 않는다
                    hide = _point_at(poly, at + rng.uniform(*game["ahead_m"]))
                    ev["seek"] = [round(hide[0], 6), round(hide[1], 6)]
        events.append(ev)
    return events


def route_to_dict(r: WalkRoute | None) -> dict | None:
    if not r:
        return None
    done = set(json.loads(r.events_done_json or "[]"))
    return {
        # 이벤트 내용은 밟기 전까지 숨긴다 — 위치만 알려준다.
        "events": [{"idx": e["idx"], "lat": e["lat"], "lng": e["lng"], "done": e["idx"] in done}
                   for e in json.loads(r.events_json or "[]")],
        "route_id": r.id, "trail_id": r.trail_id, "date": r.date.isoformat(), "target_m": r.target_m, "length_m": r.length_m,
        "polyline": json.loads(r.polyline_json), "cafes": json.loads(r.cafes_json or "[]"),
        "exp_multiplier": catalog.WALK_ROUTE_MULTIPLIER, "tolerance_m": catalog.WALK_ROUTE_TOLERANCE_M,
    }


def todays_route(session: Session, user_id: str) -> WalkRoute | None:
    return (session.query(WalkRoute).filter_by(user_id=user_id, date=today_kst())
            .order_by(WalkRoute.id.desc()).first())


# ── 산책 세션 ────────────────────────────────────────────────────────────
def dist_to_polyline_m(lat: float, lng: float, poly: list) -> float:
    k = math.cos(math.radians(lat)) * 111_320
    px, py = lng * k, lat * 111_320
    best = float("inf")
    for a, b in zip(poly, poly[1:]):
        ax, ay, bx, by = a[1] * k, a[0] * 111_320, b[1] * k, b[0] * 111_320
        dx, dy = bx - ax, by - ay
        den = dx * dx + dy * dy
        t = 0.0 if den == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / den))
        best = min(best, math.hypot(px - (ax + t * dx), py - (ay + t * dy)))
    return best


def today_totals(session: Session, user_id: str) -> dict:
    rows = session.query(WalkSession).filter_by(user_id=user_id, date=today_kst()).all()
    return {
        "dist_m": round(sum(r.dist_m or 0 for r in rows), 1),
        "on_route_m": round(sum(r.on_route_m or 0 for r in rows), 1),
        "walk_min": round(sum(r.walk_s or 0 for r in rows) / 60, 1),
        "exp": sum(r.exp_given or 0 for r in rows),
        "affinity": sum(r.affinity_given or 0 for r in rows),
    }


# 앱 표시용 — 걷는 1분당 변화량
RATES = {
    "exp_per_min": catalog.WALK_EXP_PER_MIN, "route_multiplier": catalog.WALK_ROUTE_MULTIPLIER,
    "affinity_per_min": round(60 / catalog.WALK_AFFINITY_EVERY_S, 2),
    "satiety_per_min": -catalog.WALK_SATIETY_PER_MIN,
}


def session_to_dict(s: WalkSession) -> dict:
    return {
        "session_id": s.id, "route_id": s.route_id, "active": s.ended_at is None,
        "dist_m": round(s.dist_m or 0, 1), "on_route_m": round(s.on_route_m or 0, 1),
        "walk_min": round((s.walk_s or 0) / 60, 1), "rates": RATES,
        "exp": s.exp_given or 0, "affinity": s.affinity_given or 0,
        "started_at": s.started_at.isoformat(), "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "suspicious": bool(s.suspicious),
    }


def start_walk(session: Session, user_id: str, lat: float, lng: float, route_id: int | None = None) -> WalkSession:
    now = now_kst()
    for old in session.query(WalkSession).filter_by(user_id=user_id, ended_at=None).all():
        old.ended_at = now   # 앱이 종료를 못 보낸 이전 세션 정리
    if route_id is not None:
        route = session.get(WalkRoute, route_id)
        if not route or route.user_id != user_id or route.date != today_kst():
            raise GameError("오늘의 산책 코스가 아니에요.", 404)
    s = WalkSession(user_id=user_id, route_id=route_id, date=today_kst(), started_at=now,
                    last_lat=lat, last_lng=lng, last_at=now, dist_m=0, on_route_m=0,
                    exp_given=0, affinity_given=0, exp_carry=0, aff_carry_s=0, walk_s=0, suspicious=0)
    session.add(s)
    session.flush()
    return s


def _open_session(session: Session, user_id: str, session_id: int) -> WalkSession:
    s = session.get(WalkSession, session_id)
    if not s or s.user_id != user_id:
        raise GameError("산책 기록을 찾을 수 없어요.", 404)
    if s.ended_at is not None:
        raise GameError("이미 끝난 산책이에요.", 409)
    return s


def tick_walk(session: Session, user_id: str, session_id: int, lat: float, lng: float) -> dict:
    """위치 한 점 반영. 지급 결과를 돌려준다."""
    s = _open_session(session, user_id, session_id)
    now = now_kst()
    out = {"credited_m": 0.0, "on_route": False, "exp_gained": 0, "affinity_gained": 0,
           "satiety_change": 0.0, "level_ups": 0, "stage_up": None, "skipped": None, "events": [],
           "games": [], "game_progress": None}

    d = service.haversine_m(s.last_lat, s.last_lng, lat, lng)
    dt = (now - s.last_at).total_seconds()
    if d < catalog.WALK_MIN_STEP_M:
        out["skipped"] = "still"          # GPS 떨림 — 기준점을 옮기지 않는다
        return out
    if dt > catalog.WALK_MAX_GAP_S:
        s.last_lat, s.last_lng, s.last_at = lat, lng, now
        out["skipped"] = "gap"            # 오래 끊겼다 — 그 사이 이동은 인정하지 않는다
        return out
    if dt <= 0 or d / dt > catalog.WALK_MAX_SPEED_MPS:
        out["skipped"] = "too_fast"       # 차량·순간이동. 기준점 유지(요청이 몰려 온 경우는 다음에 인정)
        return out

    route = session.get(WalkRoute, s.route_id) if s.route_id else None
    on_route = False
    if route:
        poly = json.loads(route.polyline_json)
        mid = ((s.last_lat + lat) / 2, (s.last_lng + lng) / 2)
        on_route = all(dist_to_polyline_m(p[0], p[1], poly) <= catalog.WALK_ROUTE_TOLERANCE_M
                       for p in ((s.last_lat, s.last_lng), mid, (lat, lng)))

    prev_lat, prev_lng = s.last_lat, s.last_lng
    totals = today_totals(session, user_id)
    d_eff = max(0.0, min(d, catalog.WALK_DAILY_CAP_M - totals["dist_m"]))
    d_on = 0.0
    if on_route:
        # 산책로는 여러 곳을 걸을 수 있으니 길마다 한 바퀴씩, 직접 만든 코스는 하루 통틀어 한 바퀴.
        walked = (sum(r.on_route_m or 0 for r in session.query(WalkSession).filter_by(route_id=route.id))
                  if route.trail_id else totals["on_route_m"])
        bonus_left = route.length_m * catalog.WALK_ROUTE_BONUS_LAPS - walked
        d_on = max(0.0, min(d_eff, bonus_left))

    s.last_lat, s.last_lng, s.last_at = lat, lng, now
    s.dist_m = (s.dist_m or 0) + d_eff
    s.on_route_m = (s.on_route_m or 0) + d_on
    out["credited_m"], out["on_route"] = round(d_eff, 1), d_on > 0

    # 걸은 시간 — 인정 거리 비율만큼, 그리고 너무 느린 구간(제자리에서 조금씩 움직이기)은 거리로 환산해 깎는다.
    walk_s = min(dt, d / catalog.WALK_MIN_SPEED_MPS) * (d_eff / d)
    on_frac = d_on / d_eff if d_eff else 0.0
    s.walk_s = (s.walk_s or 0) + walk_s
    minutes = walk_s / 60
    s.exp_carry = (s.exp_carry or 0) + minutes * catalog.WALK_EXP_PER_MIN * (
        (1 - on_frac) + on_frac * catalog.WALK_ROUTE_MULTIPLIER)
    s.aff_carry_s = (s.aff_carry_s or 0) + walk_s

    pet = service.get_pet(session, user_id)
    if pet:
        stage_before = catalog.stage_of(pet.level)
        exp = int(s.exp_carry)
        if exp:
            s.exp_carry -= exp
            s.exp_given = (s.exp_given or 0) + exp
            out["exp_gained"] = exp
            out["level_ups"] = service.add_exp(pet, exp)
        aff_left = catalog.WALK_AFFINITY_DAILY_CAP - totals["affinity"]
        while s.aff_carry_s >= catalog.WALK_AFFINITY_EVERY_S:
            s.aff_carry_s -= catalog.WALK_AFFINITY_EVERY_S
            if aff_left > 0:
                aff_left -= 1
                s.affinity_given = (s.affinity_given or 0) + 1
                out["affinity_gained"] += 1
        if out["affinity_gained"]:
            pet.affinity = int(min(catalog.STAT_MAX, (pet.affinity or 0) + out["affinity_gained"]))
        # 걸으면 배가 고파진다
        service._settle_satiety(pet)
        hungry = min(pet.satiety, minutes * catalog.WALK_SATIETY_PER_MIN)
        pet.satiety -= hungry
        out["satiety_change"] = -round(hungry, 3)
        _advance_games(session, s, pet, prev_lat, prev_lng, lat, lng, now, out)
        if route:
            out["events"] = _trigger_events(session, user_id, route, pet, prev_lat, prev_lng, lat, lng, out, s, now)
        out["stage_up"] = service._stage_up(stage_before, pet)
    return out


def _trigger_events(session: Session, user_id: str, route: WalkRoute, pet, lat1: float, lng1: float,
                    lat2: float, lng2: float, out: dict, s: WalkSession, now) -> list[dict]:
    """방금 걸은 구간이 이벤트 지점을 스쳤으면 발동 (코스당 지점마다 1회)."""
    done = json.loads(route.events_done_json or "[]")
    fired = []
    for e in json.loads(route.events_json or "[]"):
        if e["idx"] in done:
            continue
        if dist_to_polyline_m(e["lat"], e["lng"], [[lat1, lng1], [lat2, lng2]]) > catalog.WALK_EVENT_RADIUS_M:
            continue
        done.append(e["idx"])
        if e["kind"].startswith("game:"):
            fired.append(_offer_game(session, s, e, pet, now))
            continue
        spec = catalog.WALK_EVENT_BY_ID[e["kind"]]
        if spec.get("item_id"):
            service.add_item(session, user_id, spec["item_id"], spec.get("qty", 1))
        if spec.get("affinity"):
            pet.affinity = int(min(catalog.STAT_MAX, (pet.affinity or 0) + spec["affinity"]))
            out["affinity_gained"] += spec["affinity"]
        if spec.get("exp"):
            out["exp_gained"] += spec["exp"]
            out["level_ups"] += service.add_exp(pet, spec["exp"])
        fired.append({"type": "instant", "idx": e["idx"], "kind": spec["id"], "title": spec["title"], "message": spec["message"],
                      "item_id": spec.get("item_id"), "qty": spec.get("qty", 1) if spec.get("item_id") else 0,
                      "exp": spec.get("exp", 0), "affinity": spec.get("affinity", 0)})
    if fired:
        route.events_done_json = json.dumps(done)
    return fired


def end_walk(session: Session, user_id: str, session_id: int, steps: int | None = None) -> WalkSession:
    s = _open_session(session, user_id, session_id)
    s.ended_at = now_kst()
    if steps is not None:
        s.steps = steps
        # 걸음 수 대조 — 이동 거리에 비해 걸음이 터무니없이 적으면 표시만 한다(보상 회수는 하지 않음).
        if (s.dist_m or 0) >= catalog.WALK_STEP_CHECK_MIN_M and steps < (s.dist_m or 0) / catalog.WALK_MAX_STRIDE_M:
            s.suspicious = 1
    return s


# ── 미니게임 (산책 중 이벤트 지점에서 펫이 놀자고 한다) ───────────────────
# mode: pace(정해진 거리를 빨리 걷기)·seek(코스 앞쪽에 숨은 펫 찾기)는 서버가 위치 보고로 판정한다.
#       client 는 앱 화면에서 하고 별 개수(0~3)를 보고한다.
def _pet_name(pet) -> str:
    return pet.nickname or catalog.PET_SPECIES[catalog.PET_IDS.index(pet.species)]["name"]


def _game_public(spec: dict, pet) -> dict:
    out = {"game": spec["id"], "title": spec["title"], "message": spec["intro"].format(pet=_pet_name(pet)),
           "mode": spec["mode"], "limit_s": spec["limit_s"], "needs_stop": spec["needs_stop"], "max_score": 3}
    for key in ("distance_m", "radius_m", "stars_s", "min_s"):
        if key in spec:
            out[key] = spec[key]
    return out


def _offer_game(session: Session, s: WalkSession, e: dict, pet, now) -> dict:
    spec = catalog.MINIGAME_BY_ID[e["kind"][5:]]
    for old in session.query(WalkGame).filter_by(session_id=s.id, finished_at=None).all():
        old.finished_at, old.stars, old.reason = now, 0, "abandoned"   # 한 번에 하나만
    hide = e.get("seek") or [None, None]
    g = WalkGame(user_id=s.user_id, session_id=s.id, route_id=s.route_id, event_idx=e["idx"], game=spec["id"],
                 started_at=now, start_dist_m=s.dist_m or 0, target_lat=hide[0], target_lng=hide[1])
    session.add(g)
    session.flush()
    return {"type": "minigame", "idx": e["idx"], "kind": e["kind"], "play_id": g.id, **_game_public(spec, pet),
            "item_id": None, "qty": 0, "exp": 0, "affinity": 0}


def _stars_for(spec: dict, elapsed: float) -> int:
    t3, t2, t1 = spec["stars_s"]
    return 3 if elapsed <= t3 else 2 if elapsed <= t2 else 1 if elapsed <= t1 else 0


def _finish_game(session: Session, g: WalkGame, pet, stars: int, reason: str, now) -> dict:
    spec = catalog.MINIGAME_BY_ID[g.game]
    g.finished_at, g.stars, g.reason = now, stars, reason
    reward = catalog.WALK_GAME_REWARDS[stars] if reason == "done" and pet else {}
    level_ups = 0
    if reward.get("exp"):
        level_ups = service.add_exp(pet, reward["exp"])
    if reward.get("affinity"):
        pet.affinity = int(min(catalog.STAT_MAX, (pet.affinity or 0) + reward["affinity"]))
    if reward.get("item_id"):
        service.add_item(session, g.user_id, reward["item_id"], reward.get("qty", 1))
    return {"play_id": g.id, "game": g.game, "title": spec["title"], "stars": stars, "reason": reason,
            "elapsed_s": round((now - g.started_at).total_seconds()),
            "exp": reward.get("exp", 0), "affinity": reward.get("affinity", 0),
            "item_id": reward.get("item_id"), "qty": reward.get("qty", 1) if reward.get("item_id") else 0,
            "level_ups": level_ups}


def _advance_games(session: Session, s: WalkSession, pet, lat1: float, lng1: float, lat2: float, lng2: float,
                   now, out: dict) -> None:
    """진행 중인 게임을 방금 걸은 구간으로 판정한다."""
    for g in session.query(WalkGame).filter_by(session_id=s.id, finished_at=None).all():
        spec = catalog.MINIGAME_BY_ID[g.game]
        elapsed = (now - g.started_at).total_seconds()
        progress = {"play_id": g.id, "game": g.game, "elapsed_s": round(elapsed),
                    "remaining_s": max(0, round(spec["limit_s"] - elapsed))}
        reached = False
        if spec["mode"] == "pace":
            moved = (s.dist_m or 0) - (g.start_dist_m or 0)
            reached = moved >= spec["distance_m"]
            progress["remaining_m"] = max(0, round(spec["distance_m"] - moved))
        elif spec["mode"] == "seek":
            reached = dist_to_polyline_m(g.target_lat, g.target_lng,
                                         [[lat1, lng1], [lat2, lng2]]) <= spec["radius_m"]
            # 숨은 곳까지 남은 거리 — 앱이 가까워요/멀어요 힌트로 쓴다
            progress["distance_m"] = round(service.haversine_m(lat2, lng2, g.target_lat, g.target_lng))
        if elapsed > spec["limit_s"]:
            result = _finish_game(session, g, pet, 0, "timeout", now)
        elif reached:
            result = _finish_game(session, g, pet, _stars_for(spec, elapsed), "done", now)
        else:
            out["game_progress"] = progress
            continue
        out["games"].append(result)
        out["exp_gained"] += result["exp"]
        out["affinity_gained"] += result["affinity"]
        out["level_ups"] += result["level_ups"]


def finish_game(session: Session, user_id: str, play_id: int, score: int | None = None) -> dict:
    """앱에서 하는 게임의 결과 보고. 서버 판정 게임에 보내면 포기로 처리한다."""
    g = session.get(WalkGame, play_id)
    if not g or g.user_id != user_id:
        raise GameError("게임을 찾을 수 없어요.", 404)
    if g.finished_at is not None:
        raise GameError("이미 끝난 게임이에요.", 409)
    spec = catalog.MINIGAME_BY_ID[g.game]
    now = now_kst()
    elapsed = (now - g.started_at).total_seconds()
    pet = service.get_pet(session, user_id)
    if spec["mode"] != "client":
        return _finish_game(session, g, pet, 0, "gave_up", now)
    if elapsed > spec["limit_s"]:
        return _finish_game(session, g, pet, 0, "timeout", now)
    if elapsed < spec["min_s"]:
        raise GameError("아직 게임이 끝나지 않았어요.")
    return _finish_game(session, g, pet, max(0, min(3, int(score or 0))), "done", now)
