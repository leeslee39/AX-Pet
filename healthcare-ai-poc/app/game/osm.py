"""OSM 보행로 캐시 — 간식 핀을 길 위에 놓고 산책 코스를 만들기 위한 도로 데이터.

Overpass API는 느리고(수십 초 걸릴 때가 있다) 호출 제한이 있어서, 타일(약 1.1km) 단위로 받아
SQLite(osm_tiles)에 저장해 두고 재사용한다.
지도 조회(nearby_spots)는 절대 기다리지 않는다 — 캐시에 없으면 백그라운드로 받아 두고 이번 응답은
기존 방식(칸 안 무작위 좌표)으로 대체한다. 산책 코스 생성만 동기로 기다린다.
"""
import heapq
import json
import logging
import math
import threading
from datetime import timedelta

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.game import catalog
from app.game.models import OsmTile
from app.utils.timeutil import now_kst

log = logging.getLogger("game.osm")

TILE_CELLS = 5                      # 타일 한 변 = 지도 칸 5개 (약 1.1km)
RETRY_AFTER = timedelta(minutes=10)  # 실패한 타일 재시도 간격
DENSIFY_M = 15                      # 핀 후보 점 간격

# highway 종류 → 경로 탐색 비용 배수 (작을수록 선호). 차도(primary 등)는 아예 받지 않는다.
WALK_HIGHWAYS: dict[str, float] = {
    "footway": 1.0, "path": 1.0, "pedestrian": 1.0, "living_street": 1.1, "track": 1.1,
    "cycleway": 1.15, "residential": 1.2, "steps": 1.5, "service": 1.5,
}
# 핀을 놓을 길 — 주차장 진입로(service)·계단은 뺀다. 이런 길밖에 없는 칸에서만 전체를 쓴다.
PIN_HIGHWAYS = set(WALK_HIGHWAYS) - {"service", "steps"}

_mem: dict[tuple[int, int], list] = {}          # 타일 → ways (프로세스 캐시)
_cell_cache: dict[tuple[int, int], list] = {}   # 칸 → 핀 후보 점
_inflight: set[tuple[int, int]] = set()
_state_lock = threading.Lock()
_fetch_lock = threading.Lock()                  # Overpass 요청은 한 번에 하나만
_async_enabled = True                           # 테스트에서 백그라운드 조회를 끈다


# ── 좌표 헬퍼 ────────────────────────────────────────────────────────────
def dist_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """짧은 거리용 평면 근사 (수 km 이내에서 오차 무시 가능)."""
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat2 - lat1) * 111_320, (lng2 - lng1) * 111_320 * k)


def tile_of_cell(cx: int, cy: int) -> tuple[int, int]:
    return cx // TILE_CELLS, cy // TILE_CELLS


def tile_of(lat: float, lng: float) -> tuple[int, int]:
    return tile_of_cell(math.floor(lat / catalog.CELL_LAT), math.floor(lng / catalog.CELL_LNG))


def tile_bounds(tx: int, ty: int) -> tuple[float, float, float, float]:
    """(남, 서, 북, 동)"""
    s = tx * TILE_CELLS * catalog.CELL_LAT
    w = ty * TILE_CELLS * catalog.CELL_LNG
    return s, w, s + TILE_CELLS * catalog.CELL_LAT, w + TILE_CELLS * catalog.CELL_LNG


def tiles_around(lat: float, lng: float, radius_m: float) -> set[tuple[int, int]]:
    dlat = radius_m / 111_320
    dlng = radius_m / (111_320 * math.cos(math.radians(lat)))
    x0, y0 = tile_of(lat - dlat, lng - dlng)
    x1, y1 = tile_of(lat + dlat, lng + dlng)
    return {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}


def _rect(tiles: set[tuple[int, int]]) -> set[tuple[int, int]]:
    xs, ys = [t[0] for t in tiles], [t[1] for t in tiles]
    return {(x, y) for x in range(min(xs), max(xs) + 1) for y in range(min(ys), max(ys) + 1)}


# ── Overpass ─────────────────────────────────────────────────────────────
def _fetch_area(tiles: set[tuple[int, int]]) -> dict[tuple[int, int], list]:
    """tiles 를 감싸는 사각형을 한 번에 받아 타일별 ways 로 나눈다. (테스트에서 대체한다)"""
    rect = _rect(tiles)
    s, w = min(tile_bounds(*t)[0] for t in rect), min(tile_bounds(*t)[1] for t in rect)
    n, e = max(tile_bounds(*t)[2] for t in rect), max(tile_bounds(*t)[3] for t in rect)
    kinds = "|".join(WALK_HIGHWAYS)
    query = (f'[out:json][timeout:{int(settings.game_osm_timeout_s)}];'
             f'way[highway~"^({kinds})$"]({s:.6f},{w:.6f},{n:.6f},{e:.6f});out geom;')
    # 공개 Overpass 서버는 502·과부하가 잦다 — 쉼표로 적은 미러를 차례로 시도한다.
    last: Exception | None = None
    for url in [u.strip() for u in settings.game_osm_url.split(",") if u.strip()]:
        try:
            r = httpx.post(url, data={"data": query}, headers={"User-Agent": "ax-healthcare-poc/0.1"},
                           timeout=settings.game_osm_timeout_s + 10)
            r.raise_for_status()
            return split_ways(r.json()["elements"], rect)   # 오류 페이지(HTML)면 여기서 예외
        except Exception as e:
            log.warning("Overpass 실패 %s: %s", url, e)
            last = e
    raise last or RuntimeError("game_osm_url 이 비어 있습니다")


def split_ways(elements: list[dict], rect: set[tuple[int, int]]) -> dict[tuple[int, int], list]:
    out: dict[tuple[int, int], list] = {t: [] for t in rect}
    for el in elements:
        tags = el.get("tags") or {}
        hw = tags.get("highway")
        if el.get("type") != "way" or hw not in WALK_HIGHWAYS:
            continue
        if tags.get("access") in ("private", "no") or tags.get("foot") in ("no", "private"):
            continue
        if tags.get("service") in ("driveway", "parking_aisle") or tags.get("indoor") == "yes":
            continue
        pairs = [(nid, g) for nid, g in zip(el.get("nodes") or [], el.get("geometry") or []) if g]
        if len(pairs) < 2:
            continue
        way = {"id": el["id"], "hw": hw, "n": [nid for nid, _ in pairs],
               "p": [[round(g["lat"], 6), round(g["lon"], 6)] for _, g in pairs]}
        seen = set()
        for la, lo in way["p"]:
            t = tile_of(la, lo)
            if t in out and t not in seen:
                seen.add(t)
                out[t].append(way)
    return out


# ── 캐시 ─────────────────────────────────────────────────────────────────
def _load(session: Session, tiles: set[tuple[int, int]]) -> tuple[dict, set]:
    """(캐시된 타일 → ways, 받아와야 할 타일)"""
    found = {t: _mem[t] for t in tiles if t in _mem}
    rest = tiles - set(found)
    if not rest:
        return found, set()
    rows = session.query(OsmTile).filter(
        OsmTile.tx.in_({t[0] for t in rest}), OsmTile.ty.in_({t[1] for t in rest})).all()
    missing = set(rest)
    now = now_kst()
    for row in rows:
        t = (row.tx, row.ty)
        if t not in rest:
            continue
        if row.status == "ok":
            ways = json.loads(row.ways_json or "[]")
            with _state_lock:
                _mem[t] = ways
            found[t] = ways
            missing.discard(t)
        elif row.fetched_at and now - row.fetched_at < RETRY_AFTER:
            missing.discard(t)   # 방금 실패 — 잠시 재시도하지 않는다
    return found, missing


def _fetch_and_store(tiles: set[tuple[int, int]]) -> None:
    from app.db.sql_store import get_session   # 순환 import 방지
    with _fetch_lock:
        session = get_session()
        try:
            _, missing = _load(session, tiles)
            if not missing:
                return
            try:
                got = _fetch_area(missing)
                status = "ok"
            except Exception as e:  # 네트워크·Overpass 장애 — 게임은 계속 돌아가야 한다
                log.warning("OSM 보행로 조회 실패 tiles=%s: %s", sorted(missing), e)
                got, status = {t: None for t in missing}, "error"
            now = now_kst()
            for t, ways in got.items():
                row = session.get(OsmTile, t)
                if row and row.status == "ok" and status != "ok":
                    continue
                if not row:
                    row = OsmTile(tx=t[0], ty=t[1])
                    session.add(row)
                row.status, row.fetched_at = status, now
                row.ways_json = json.dumps(ways, separators=(",", ":")) if ways is not None else None
            session.commit()
        finally:
            session.close()
            with _state_lock:
                _inflight.difference_update(tiles)


def get_tiles(session: Session, tiles: set[tuple[int, int]], fetch: str = "none") -> dict:
    """캐시된 타일만 {타일: ways} 로 돌려준다. fetch: "none" | "async"(백그라운드) | "sync"(기다림)."""
    if not settings.game_osm_enabled or not tiles:
        return {}
    found, missing = _load(session, tiles)
    if missing and fetch == "sync":
        _fetch_and_store(missing)
        more, _ = _load(session, missing)
        found.update(more)
    elif missing and fetch == "async" and _async_enabled:
        with _state_lock:
            todo = missing - _inflight
            _inflight.update(todo)
        if todo:
            threading.Thread(target=_fetch_and_store, args=(todo,), daemon=True, name="osm-fetch").start()
    return found


def clear_memory_cache() -> None:
    with _state_lock:
        _mem.clear()
        _cell_cache.clear()


# ── 핀 후보 점 ───────────────────────────────────────────────────────────
def cell_points(ways: list, cx: int, cy: int) -> list[tuple[float, float]]:
    """칸 안의 길 위 점들 (정렬되어 있어 같은 입력이면 항상 같은 목록)."""
    key = (cx, cy)
    if key in _cell_cache:
        return _cell_cache[key]
    s, w = cx * catalog.CELL_LAT, cy * catalog.CELL_LNG
    n, e = s + catalog.CELL_LAT, w + catalog.CELL_LNG

    def collect(allowed: set[str]) -> list[tuple[float, float]]:
        pts = set()
        for way in ways:
            if way["hw"] not in allowed:
                continue
            p = way["p"]
            for a, b in zip(p, p[1:]):
                if max(a[0], b[0]) < s or min(a[0], b[0]) >= n or max(a[1], b[1]) < w or min(a[1], b[1]) >= e:
                    continue
                steps = max(1, int(dist_m(a[0], a[1], b[0], b[1]) // DENSIFY_M))
                for i in range(steps + 1):
                    la = a[0] + (b[0] - a[0]) * i / steps
                    lo = a[1] + (b[1] - a[1]) * i / steps
                    if s <= la < n and w <= lo < e:
                        pts.add((round(la, 6), round(lo, 6)))
        return sorted(pts)

    pts = collect(PIN_HIGHWAYS) or collect(set(WALK_HIGHWAYS))
    with _state_lock:
        _cell_cache[key] = pts
    return pts


def nearest_walk_point(tiles: dict, lat: float, lng: float, max_m: float) -> tuple[tuple | None, bool]:
    """(lat,lng) 에서 max_m 안의 가장 가까운 길 위 점. 둘째 값은 그 자리의 길 정보가 캐시에 있는지."""
    cx, cy = math.floor(lat / catalog.CELL_LAT), math.floor(lng / catalog.CELL_LNG)
    known = tile_of_cell(cx, cy) in tiles
    best, best_d = None, max_m
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            ways = tiles.get(tile_of_cell(cx + dx, cy + dy))
            if ways is None:
                continue
            for p in cell_points(ways, cx + dx, cy + dy):
                if abs(p[0] - lat) * 111_320 > best_d:
                    continue
                d = dist_m(lat, lng, p[0], p[1])
                if d < best_d:
                    best, best_d = p, d
    return best, known


# ── 보행 그래프 ──────────────────────────────────────────────────────────
class Graph:
    def __init__(self) -> None:
        self.pos: dict[int, tuple[float, float]] = {}
        self.adj: dict[int, list[tuple[int, float, float]]] = {}   # 이웃, 실제 m, 탐색 비용

    def nearest(self, lat: float, lng: float) -> tuple[int | None, float]:
        k = math.cos(math.radians(lat))
        best, best_d = None, float("inf")
        for nid, (la, lo) in self.pos.items():
            d = (la - lat) ** 2 + ((lo - lng) * k) ** 2
            if d < best_d:
                best, best_d = nid, d
        return best, (math.sqrt(best_d) * 111_320 if best is not None else float("inf"))

    def shortest(self, src: int, dst: int, used: set | None = None,
                 reuse_penalty: float = 2.5) -> tuple[list[int], float] | None:
        """다익스트라. used 에 든 간선(이미 지나간 길)은 비용을 올려 왕복 대신 순환이 되게 한다."""
        if src == dst:
            return [src], 0.0
        dist = {src: 0.0}
        prev: dict[int, tuple[int, float]] = {}
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if u == dst:
                break
            if d > dist.get(u, float("inf")):
                continue
            for v, meters, cost in self.adj.get(u, ()):
                if used and edge_key(u, v) in used:
                    cost *= reuse_penalty
                nd = d + cost
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    prev[v] = (u, meters)
                    heapq.heappush(heap, (nd, v))
        if dst not in prev:
            return None
        path, total, cur = [dst], 0.0, dst
        while cur != src:
            cur, meters = prev[cur]
            total += meters
            path.append(cur)
        return path[::-1], total


def edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def build_graph(tile_ways) -> Graph:
    """여러 타일의 ways → 그래프. 가장 큰 연결 덩어리만 남긴다 (끊긴 조각길로 스냅되는 것 방지)."""
    g = Graph()
    seen: set[int] = set()
    for ways in tile_ways:
        for way in ways or ():
            if way["id"] in seen:
                continue
            seen.add(way["id"])
            mult = WALK_HIGHWAYS.get(way["hw"], 1.5)
            for (n1, p1), (n2, p2) in zip(zip(way["n"], way["p"]), zip(way["n"][1:], way["p"][1:])):
                if n1 == n2:
                    continue
                g.pos[n1], g.pos[n2] = (p1[0], p1[1]), (p2[0], p2[1])
                d = dist_m(p1[0], p1[1], p2[0], p2[1])
                g.adj.setdefault(n1, []).append((n2, d, d * mult))
                g.adj.setdefault(n2, []).append((n1, d, d * mult))
    if not g.pos:
        return g
    comp_of: dict[int, int] = {}
    sizes: list[int] = []
    for start in g.pos:
        if start in comp_of:
            continue
        cid, stack, size = len(sizes), [start], 0
        comp_of[start] = cid
        while stack:
            u = stack.pop()
            size += 1
            for v, _, _ in g.adj.get(u, ()):
                if v not in comp_of:
                    comp_of[v] = cid
                    stack.append(v)
        sizes.append(size)
    keep = max(range(len(sizes)), key=sizes.__getitem__)
    g.pos = {n: p for n, p in g.pos.items() if comp_of[n] == keep}
    g.adj = {n: a for n, a in g.adj.items() if comp_of[n] == keep}
    return g
