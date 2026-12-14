"""게이미피케이션 도메인 로직 — 펫 종 판정, 스탯 계산, 지도 스팟 생성·수령, 일일 보상.

DB 세션을 인자로 받아 순수하게 동작하도록 두어 라우트·다른 에이전트에서 재사용하고 테스트하기 쉽게 한다.
"""
import hashlib
import json
import math
import random
import zlib
from datetime import date, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.game import ad_photos, catalog, noise, osm
from app.game.models import Pet, StoredPet, InventoryItem, SponsoredSpot, SpotClaim, RewardLog
from app.utils.timeutil import now_kst, today_kst


class GameError(Exception):
    """사용자에게 그대로 보여줄 수 있는 게임 규칙 위반."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ── 펫 종 판정 ───────────────────────────────────────────────────────────
# 페르소나 텍스트의 키워드로 4개 이분 축을 판정한다. 1 쪽 키워드 / 0 쪽 키워드.
_AXES: list[tuple[str, list[str], list[str]]] = [
    ("consistency", ["꾸준"], ["작심삼일", "흐지부지", "중도 포기", "오래 못"]),
    ("social",      ["그룹", "함께", "같이", "친구", "동료", "모임"], ["혼자"]),
    ("planning",    ["계획형", "계획적", "계획을", "일정을 짜"], ["즉흥"]),
    ("energy",      ["산책", "운동으로", "걷", "몸을 움직", "활동적"],
                    ["수면", "잠", "유튜브", "휴식", "누워", "먹", "식이 해소", "디지털 회피"]),
]


def _stable_bit(seed: str) -> int:
    return hashlib.sha256(seed.encode()).digest()[0] & 1


def classify_persona(user_id: str, persona_text: str | None) -> tuple[int, dict]:
    """페르소나 → (종 index, 축별 판정). 근거가 없는 축은 user_id 해시로 결정론적으로 정한다."""
    text = persona_text or ""
    axes: dict[str, dict] = {}
    index = 0
    for weight, (axis, one_kw, zero_kw) in zip((8, 4, 2, 1), _AXES):
        ones = sum(text.count(k) for k in one_kw)
        zeros = sum(text.count(k) for k in zero_kw)
        if ones != zeros:
            bit, source = (1 if ones > zeros else 0), "persona"
        else:
            bit, source = _stable_bit(f"{user_id}:{axis}"), "random"
        axes[axis] = {"value": bit, "source": source}
        index += bit * weight
    return index, axes


# ── 펫 스탯 ──────────────────────────────────────────────────────────────
def _clamp(v: float, lo: float = 0, hi: float = catalog.STAT_MAX) -> float:
    return max(lo, min(hi, v))


def current_satiety(pet: Pet, now: datetime | None = None) -> float:
    now = now or now_kst()
    hours = max(0.0, (now - (pet.satiety_updated_at or now)).total_seconds() / 3600)
    return _clamp((pet.satiety or 0) - hours * catalog.SATIETY_DECAY_PER_HOUR)


def _settle_satiety(pet: Pet) -> None:
    """감소분을 확정해 저장값에 반영한다 (스탯 변경 직전에 호출)."""
    now = now_kst()
    pet.satiety = current_satiety(pet, now)
    pet.satiety_updated_at = now


def add_exp(pet: Pet, amount: int) -> int:
    """경험치 추가 + 레벨업 처리. 오른 레벨 수를 반환."""
    if amount <= 0 or pet.level >= catalog.MAX_LEVEL:
        return 0
    pet.exp = (pet.exp or 0) + amount
    gained = 0
    while pet.level < catalog.MAX_LEVEL and pet.exp >= catalog.exp_to_next(pet.level):
        pet.exp -= catalog.exp_to_next(pet.level)
        pet.level += 1
        gained += 1
    if pet.level >= catalog.MAX_LEVEL:
        pet.exp = 0
    return gained


def pet_to_dict(pet: Pet | None) -> dict | None:
    if not pet:
        return None
    species = catalog.PET_SPECIES[catalog.PET_IDS.index(pet.species)]
    return {
        "species": pet.species,
        "name": pet.nickname or species["name"],
        "trait": species["trait"],
        "level": pet.level,
        "stage": catalog.stage_of(pet.level),
        "exp": pet.exp,
        "exp_to_next": catalog.exp_to_next(pet.level) if pet.level < catalog.MAX_LEVEL else 0,
        "affinity": int(pet.affinity or 0),
        "satiety": round(current_satiety(pet)),
        "axes": json.loads(pet.axes_json) if pet.axes_json else None,
        "hatched_at": pet.hatched_at.isoformat() if pet.hatched_at else None,
    }


def get_pet(session: Session, user_id: str) -> Pet | None:
    return session.get(Pet, user_id)


def hatch_pet(session: Session, user_id: str, persona_text: str | None) -> tuple[Pet, bool]:
    """펫 부화. 이미 있으면 기존 펫을 그대로 돌려준다 (멱등). (pet, 새로 부화했는지)"""
    pet = get_pet(session, user_id)
    if pet:
        return pet, False
    index, axes = classify_persona(user_id, persona_text)
    pet = Pet(
        user_id=user_id,
        species=catalog.PET_IDS[index],
        axes_json=json.dumps(axes, ensure_ascii=False),
        level=1, exp=0, affinity=0,
        satiety=catalog.START_SATIETY, satiety_updated_at=now_kst(),
    )
    session.add(pet)
    session.flush()
    return pet, True


# ── 펫 여러 마리 ─────────────────────────────────────────────────────────
# 키우는 펫은 항상 한 마리. 성체가 되면 보관함으로 보내고 다음 펫(알)을 들이거나, 보관함의 펫과 교대한다.
_PET_FIELDS = ("species", "nickname", "axes_json", "level", "exp", "affinity", "satiety", "hatched_at")


def is_adult(pet: Pet | None) -> bool:
    return bool(pet) and catalog.stage_of(pet.level) == "adult"


def stored_pets(session: Session, user_id: str) -> list[StoredPet]:
    return session.query(StoredPet).filter_by(user_id=user_id).order_by(StoredPet.id).all()


def stored_to_dict(p: StoredPet) -> dict:
    species = catalog.PET_SPECIES[catalog.PET_IDS.index(p.species)]
    return {
        "pet_id": p.id, "species": p.species, "name": p.nickname or species["name"], "trait": species["trait"],
        "level": p.level, "stage": catalog.stage_of(p.level), "exp": p.exp,
        "affinity": int(p.affinity or 0), "satiety": round(p.satiety or 0),
        "hatched_at": p.hatched_at.isoformat() if p.hatched_at else None,
    }


def _store_active(session: Session, pet: Pet) -> StoredPet:
    _settle_satiety(pet)   # 보관 중에는 포만감이 줄지 않게 지금 값으로 고정
    stored = StoredPet(user_id=pet.user_id, **{f: getattr(pet, f) for f in _PET_FIELDS})
    session.add(stored)
    return stored


def available_species(session: Session, user_id: str) -> list[str]:
    """아직 한 번도 키우지 않은 종."""
    pet = get_pet(session, user_id)
    owned = {p.species for p in stored_pets(session, user_id)} | ({pet.species} if pet else set())
    return [s for s in catalog.PET_IDS if s not in owned]


def adopt_next_pet(session: Session, user_id: str, species: str | None = None) -> Pet:
    """키우는 펫이 성체일 때만: 보관함으로 보내고 새 알을 들인다. species 를 비우면 안 키워 본 종 중 하나."""
    pet = get_pet(session, user_id)
    if not pet:
        raise GameError("아직 부화한 펫이 없어요.", 404)
    if not is_adult(pet):
        need = dict(catalog.STAGES)["adult"]
        raise GameError(f"지금 펫이 성체(Lv.{need})가 되어야 다음 친구를 들일 수 있어요. (현재 Lv.{pet.level})")
    free = available_species(session, user_id)
    if not free:
        raise GameError("모든 친구를 다 키웠어요!")
    if species is None:
        owned_n = len(catalog.PET_IDS) - len(free)
        species = random.Random(f"{user_id}|next|{owned_n}").choice(free)
    elif species not in catalog.PET_IDS:
        raise GameError(f"알 수 없는 종: {species}")
    elif species not in free:
        raise GameError("이미 키워 본 친구예요.")
    _store_active(session, pet)
    now = now_kst()
    pet.species, pet.nickname = species, None
    pet.axes_json = None   # 페르소나 축 판정은 첫 펫에만 있다
    pet.level, pet.exp, pet.affinity = 1, 0, 0
    pet.satiety, pet.satiety_updated_at, pet.hatched_at = catalog.START_SATIETY, now, now
    session.flush()
    return pet


def switch_pet(session: Session, user_id: str, pet_id: int) -> Pet:
    """보관함의 펫과 교대. 키우는 펫이 성체일 때만 (보관함에는 성체만 있어야 하므로)."""
    pet = get_pet(session, user_id)
    if not pet:
        raise GameError("아직 부화한 펫이 없어요.", 404)
    stored = session.get(StoredPet, pet_id)
    if not stored or stored.user_id != user_id:
        raise GameError("보관함에 없는 친구예요.", 404)
    if not is_adult(pet):
        raise GameError("지금 펫이 성체가 된 뒤에 교대할 수 있어요.")
    _settle_satiety(pet)
    for f in _PET_FIELDS:
        a, b = getattr(pet, f), getattr(stored, f)
        setattr(pet, f, b)
        setattr(stored, f, a)
    pet.satiety_updated_at = stored.stored_at = now_kst()
    session.flush()
    return pet


# ── 인벤토리 ─────────────────────────────────────────────────────────────
def inventory(session: Session, user_id: str) -> list[dict]:
    rows = session.query(InventoryItem).filter_by(user_id=user_id).all()
    return [
        {"item_id": r.item_id, "qty": r.qty, **_item_public(r.item_id)}
        for r in rows if r.qty > 0 and r.item_id in catalog.ITEMS
    ]


def _item_public(item_id: str) -> dict:
    item = catalog.ITEMS[item_id]
    return {"name": item["name"], "kind": item["kind"], "effects": item["effects"]}


def add_item(session: Session, user_id: str, item_id: str, qty: int) -> None:
    if item_id not in catalog.ITEMS:
        raise GameError(f"알 수 없는 아이템: {item_id}")
    row = session.query(InventoryItem).filter_by(user_id=user_id, item_id=item_id).first()
    if not row:
        row = InventoryItem(user_id=user_id, item_id=item_id, qty=0)
        session.add(row)
    row.qty = (row.qty or 0) + qty


def use_item(session: Session, user_id: str, item_id: str) -> dict:
    """아이템을 펫에게 사용. 적용된 효과와 레벨업 수를 돌려준다."""
    pet = get_pet(session, user_id)
    if not pet:
        raise GameError("아직 부화한 펫이 없어요.", 404)
    if item_id not in catalog.ITEMS:
        raise GameError(f"알 수 없는 아이템: {item_id}")
    row = session.query(InventoryItem).filter_by(user_id=user_id, item_id=item_id).first()
    if not row or row.qty <= 0:
        raise GameError("가진 아이템이 없어요.")

    effects = catalog.ITEMS[item_id]["effects"]
    if "satiety" in effects and current_satiety(pet) >= catalog.STAT_MAX:
        raise GameError("배가 불러서 더 못 먹어요.")

    row.qty -= 1
    stage_before = catalog.stage_of(pet.level)
    _settle_satiety(pet)
    pet.satiety = _clamp(pet.satiety + effects.get("satiety", 0))
    pet.affinity = int(_clamp((pet.affinity or 0) + effects.get("affinity", 0)))
    level_ups = add_exp(pet, effects.get("exp", 0))
    return {"applied": effects, "level_ups": level_ups, "stage_up": _stage_up(stage_before, pet)}


def _stage_up(before: str, pet: Pet) -> str | None:
    """단계가 올랐으면 새 단계 이름, 아니면 None."""
    after = catalog.stage_of(pet.level)
    return after if after != before else None


# ── 지도 스팟 ────────────────────────────────────────────────────────────
def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _cell_of(lat: float, lng: float) -> tuple[int, int]:
    return math.floor(lat / catalog.CELL_LAT), math.floor(lng / catalog.CELL_LNG)


def _random_spot(user_id: str, day: date, cx: int, cy: int, k: int,
                 points: list | None = None) -> dict:
    """(사용자, 날짜, 셀, 번호)로 결정론적인 랜덤 스팟 하나.

    points(칸 안의 길 위 점들)가 있으면 그중 하나에, 없으면 칸 안 무작위 좌표에 놓는다.
    두 경우 모두 같은 난수 u 를 쓰므로 보상 아이템은 같다.
    """
    spot_id = f"r:{day.isoformat()}:{cx}:{cy}:{k}"
    rng = random.Random(f"{user_id}|{spot_id}")
    u, v = rng.random(), rng.random()
    lat = (cx + 0.1 + u * 0.8) * catalog.CELL_LAT
    lng = (cy + 0.1 + v * 0.8) * catalog.CELL_LNG
    if points:
        lat, lng = points[min(len(points) - 1, int(u * len(points)))]
    weights = [w for *_, w in catalog.RANDOM_SPOT_TABLE]
    item_id, qty, bonus_exp, _ = rng.choices(catalog.RANDOM_SPOT_TABLE, weights=weights)[0]
    return {
        "spot_id": spot_id, "kind": "random", "lat": lat, "lng": lng, "on_road": bool(points),
        "item_id": item_id, "qty": qty, "bonus_exp": bonus_exp,
        "title": catalog.ITEMS[item_id]["name"], "sponsor": None, "message": None,
        "image_url": None, "image_credit": None,
    }


# ── 노이즈 스폰 ──────────────────────────────────────────────────────────
def spawn_slot(now: datetime | None = None) -> str:
    """지금의 스폰 시간대. 이 값이 바뀌면 간식이 전부 새로 깔린다."""
    now = now or now_kst()
    hours = catalog.SPAWN_SLOT_HOURS
    if hours >= 24:
        return now.date().isoformat()
    return f"{now.date().isoformat()}T{now.hour // hours:02d}"


def spawn_value(slot: str, i: int, j: int) -> float:
    """표본 (i, j) 의 노이즈 값. i·j 는 위도·경도를 표본 간격으로 나눈 정수."""
    k = catalog.SPAWN_STEP_M / catalog.SPAWN_WAVELENGTH_M
    return noise.fbm(zlib.crc32(slot.encode()), j * k, i * k)


def _spawn_spot(slot: str, i: int, j: int, tiles: dict | None = None) -> dict | None:
    """표본 (i, j) 의 노이즈가 기준을 넘으면 간식 하나. tiles 를 주면 가장 가까운 보행로로 옮긴다."""
    value = spawn_value(slot, i, j)
    if value < catalog.SPAWN_THRESHOLD:
        return None
    rng = random.Random(f"{slot}|{i}|{j}")
    jitter = catalog.SPAWN_JITTER_M / catalog.SPAWN_STEP_M
    lat = (i + (rng.random() * 2 - 1) * jitter) * catalog.SPAWN_LAT_STEP
    lng = (j + (rng.random() * 2 - 1) * jitter) * catalog.SPAWN_LNG_STEP
    rare = value >= catalog.SPAWN_RARE_THRESHOLD
    table = catalog.RARE_SPOT_TABLE if rare else catalog.COMMON_SPOT_TABLE
    item_id, qty, bonus_exp, _ = rng.choices(table, weights=[w for *_, w in table])[0]
    spot = {
        "spot_id": f"n:{slot}:{i}:{j}", "kind": "random", "lat": lat, "lng": lng, "on_road": False,
        "rare": rare, "item_id": item_id, "qty": qty, "bonus_exp": bonus_exp,
        "title": catalog.ITEMS[item_id]["name"], "sponsor": None, "message": None,
        "image_url": None, "image_credit": None,
    }
    if tiles:
        point, known = osm.nearest_walk_point(tiles, lat, lng, catalog.SPAWN_SNAP_M)
        if point:
            spot.update(lat=point[0], lng=point[1], on_road=True, _alt=(lat, lng))
        elif known:
            spot["_no_road"] = True     # 길 정보는 있는데 근처에 보행로가 없다 (산·물 위·건물 안)
    return spot


def _sponsored_to_dict(s: SponsoredSpot) -> dict:
    return {
        # 광고주 없이 운영자가 놓은 스팟은 '이벤트' — 앱에서 일반 간식(주황 핀)처럼 보인다
        "spot_id": f"s:{s.id}", "kind": "sponsored" if s.sponsor else "event", "lat": s.lat, "lng": s.lng,
        "item_id": s.item_id, "qty": s.qty, "bonus_exp": s.bonus_exp,
        "title": s.title, "sponsor": s.sponsor, "message": s.message,
        "image_url": ad_photos.photo_url(s.id), "image_credit": ad_photos.photo_credit(s.id),
    }


def _active_sponsored(session: Session) -> list[SponsoredSpot]:
    now = now_kst()
    rows = session.query(SponsoredSpot).all()
    return [s for s in rows if (not s.starts_at or s.starts_at <= now) and (not s.ends_at or now <= s.ends_at)]


def nearby_spots(session: Session, user_id: str, lat: float, lng: float,
                 sponsored_radius_m: float = 2000) -> list[dict]:
    """주변의 간식(노이즈 스폰, 모두가 공유) + 반경 내 광고 스팟. 누가 이미 가져간 간식은 빼고 돌려준다."""
    day = today_kst()
    slot = spawn_slot()
    cx, cy = _cell_of(lat, lng)
    r = catalog.SPAWN_VIEW_CELLS

    # 길 정보 — 캐시에 있는 타일만 쓴다. 없으면 백그라운드로 받아 두고 이번에는 표본 위치 그대로 보여준다.
    tiles = osm.get_tiles(session, osm.tiles_around(lat, lng, 1100), fetch="async")
    i0 = math.ceil((cx - r) * catalog.CELL_LAT / catalog.SPAWN_LAT_STEP)
    i1 = math.floor((cx + r + 1) * catalog.CELL_LAT / catalog.SPAWN_LAT_STEP)
    j0 = math.ceil((cy - r) * catalog.CELL_LNG / catalog.SPAWN_LNG_STEP)
    j1 = math.floor((cy + r + 1) * catalog.CELL_LNG / catalog.SPAWN_LNG_STEP)
    found = [s for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)
             if (s := _spawn_spot(slot, i, j, tiles)) is not None]
    # 근처에 보행로가 없는 자리는 뺀다. 다만 보행로가 아예 없는 지역이면 0개가 되지 않게 그대로 둔다.
    usable = [s for s in found if not s.get("_no_road")] or found
    spots: list[dict] = []
    for s in usable:
        s.pop("_alt", None)
        s.pop("_no_road", None)
        if s["on_road"] and any(o["on_road"] and osm.dist_m(s["lat"], s["lng"], o["lat"], o["lng"])
                                < catalog.SPAWN_MIN_GAP_M for o in spots):
            continue        # 여러 표본이 같은 길 위 한 점으로 모였다
        spots.append(s)
    shared_ids = [s["spot_id"] for s in spots]
    taken = {c.spot_id for c in session.query(SpotClaim.spot_id).filter(SpotClaim.spot_id.in_(shared_ids))}
    spots = [s for s in spots if s["spot_id"] not in taken]

    ads = [
        _sponsored_to_dict(s) for s in _active_sponsored(session)
        if haversine_m(lat, lng, s.lat, s.lng) <= sponsored_radius_m
    ]
    keys = {s["spot_id"]: _claim_key(s["spot_id"], day, s["kind"] == "event") for s in ads}
    mine = {
        c.spot_id for c in session.query(SpotClaim.spot_id)
        .filter(SpotClaim.user_id == user_id, SpotClaim.spot_id.in_(list(keys.values())))
    }
    # 이벤트 간식은 누가 가져갔든 사라진다 (선착순)
    events_taken = {
        c.spot_id for c in session.query(SpotClaim.spot_id)
        .filter(SpotClaim.spot_id.in_([k for k in keys.values() if k.startswith("e:")]))
    }
    spots += [s for s in ads if keys[s["spot_id"]] not in mine and keys[s["spot_id"]] not in events_taken]
    for s in spots:
        s["distance_m"] = round(haversine_m(lat, lng, s["lat"], s["lng"]))
    return spots


def _claim_key(spot_id: str, day: date, event: bool = False) -> str:
    """수령 기록 키. 광고 스팟은 하루 1회라 날짜를 붙인다 (랜덤 스팟 id 에는 이미 날짜가 있다).
    운영자 이벤트 간식은 모두 통틀어 한 번(선착순) — 'e:<id>' 하나만 남는다."""
    if event:
        return f"e:{spot_id.partition(':')[2]}"
    return f"{spot_id}@{day.isoformat()}" if spot_id.startswith("s:") else spot_id


def _resolve_spot(session: Session, user_id: str, spot_id: str) -> dict:
    kind, _, rest = spot_id.partition(":")
    if kind == "n":
        try:
            slot, i, j = rest.rsplit(":", 2)
            i, j = int(i), int(j)
        except ValueError:
            raise GameError("잘못된 스팟입니다.")
        if slot != spawn_slot():
            raise GameError("이미 사라진 간식이에요.")
        tiles = osm.get_tiles(session, osm.tiles_around(i * catalog.SPAWN_LAT_STEP, j * catalog.SPAWN_LNG_STEP, 300))
        spot = _spawn_spot(slot, i, j, tiles)
        if spot is None:
            raise GameError("잘못된 스팟입니다.")
        spot.pop("_no_road", None)
        return spot
    if kind == "r":
        try:
            day_s, cx, cy, k = rest.split(":")
            day, cx, cy, k = date.fromisoformat(day_s), int(cx), int(cy), int(k)
        except ValueError:
            raise GameError("잘못된 스팟입니다.")
        if day != today_kst() or not 0 <= k < catalog.SPOTS_PER_CELL:
            raise GameError("오늘의 스팟이 아니에요.")
        legacy = _random_spot(user_id, day, cx, cy, k)
        tile = osm.tile_of_cell(cx, cy)
        ways = osm.get_tiles(session, {tile}).get(tile)
        points = osm.cell_points(ways, cx, cy) if ways is not None else None
        if not points:
            return legacy
        # 목록을 받은 뒤에 길 데이터가 도착했을 수 있다 — 예전 위치에서도 받을 수 있게 남겨 둔다.
        return {**_random_spot(user_id, day, cx, cy, k, points), "_alt": (legacy["lat"], legacy["lng"])}
    if kind == "s" and rest.isdigit():
        s = session.get(SponsoredSpot, int(rest))
        if s and s in _active_sponsored(session):
            return _sponsored_to_dict(s)
        raise GameError("종료된 이벤트예요.")
    raise GameError("잘못된 스팟입니다.")


def claim_spot(session: Session, user_id: str, spot_id: str, lat: float, lng: float,
               radius_m: float) -> dict:
    """현재 위치가 스팟 반경 안이면 보상 지급. 1인 1회."""
    spot = _resolve_spot(session, user_id, spot_id)
    alt = spot.pop("_alt", None)
    distance = haversine_m(lat, lng, spot["lat"], spot["lng"])
    if alt:
        distance = min(distance, haversine_m(lat, lng, alt[0], alt[1]))
    if distance > radius_m:
        raise GameError(f"조금 더 가까이 가야 해요 (약 {round(distance)}m 남음).")
    event = spot.get("kind") == "event"
    key = _claim_key(spot_id, today_kst(), event)
    if session.query(SpotClaim).filter_by(user_id=user_id, spot_id=key).first():
        raise GameError("오늘은 이미 받았어요. 내일 다시 오세요!" if spot_id.startswith("s:") and not event
                        else "이미 받은 보상이에요.", 409)
    # 노이즈 간식·운영자 이벤트 간식은 모두가 공유 — 먼저 간 사람 것
    shared = spot_id.startswith("n:") or event
    if shared and session.query(SpotClaim).filter_by(spot_id=key).first():
        raise GameError("다른 친구가 먼저 가져갔어요.", 409)

    session.add(SpotClaim(user_id=user_id, spot_id=key))
    if shared:
        try:
            session.flush()                 # 동시에 눌렀으면 DB 유일 인덱스가 한 명만 통과시킨다
        except IntegrityError:
            session.rollback()
            raise GameError("다른 친구가 먼저 가져갔어요.", 409)
    add_item(session, user_id, spot["item_id"], spot["qty"])
    level_ups, stage_up = 0, None
    pet = get_pet(session, user_id)
    if pet and spot["bonus_exp"]:
        stage_before = catalog.stage_of(pet.level)
        level_ups = add_exp(pet, spot["bonus_exp"])
        stage_up = _stage_up(stage_before, pet)
    return {"spot": spot, "level_ups": level_ups, "stage_up": stage_up}


def create_sponsored_spot(session: Session, **fields) -> SponsoredSpot:
    if fields.get("item_id") not in catalog.ITEMS:
        raise GameError(f"알 수 없는 아이템: {fields.get('item_id')}")
    spot = SponsoredSpot(**fields)
    session.add(spot)
    session.flush()
    return spot


def sponsored_stats(session: Session, days: int = 14) -> list[dict]:
    """광고 스팟별 방문(수령) 집계 — 과금·보고용."""
    from datetime import timedelta
    from app.game.models import WalkRoute
    today = today_kst()
    since = today - timedelta(days=days - 1)
    claims: dict[int, list[tuple[str, str | None]]] = {}
    for c in session.query(SpotClaim).filter(SpotClaim.spot_id.like("s:%")).all():
        body, _, day_s = c.spot_id[2:].partition("@")
        if body.isdigit():
            claims.setdefault(int(body), []).append((c.user_id, day_s or c.claimed_at.date().isoformat()))
    routed: dict[int, int] = {}
    for (cafes_json,) in session.query(WalkRoute.cafes_json).filter(WalkRoute.date >= since):
        for cafe in json.loads(cafes_json or "[]"):
            sid = int(cafe["spot_id"][2:])
            routed[sid] = routed.get(sid, 0) + 1
    out = []
    for s in session.query(SponsoredSpot).order_by(SponsoredSpot.id).all():
        rows = claims.get(s.id, [])
        by_day: dict[str, int] = {}
        for _, d in rows:
            if d >= since.isoformat():
                by_day[d] = by_day.get(d, 0) + 1
        out.append({
            "spot_id": f"s:{s.id}", "sponsor": s.sponsor, "title": s.title,
            "visits_total": len(rows), "visits_today": by_day.get(today.isoformat(), 0),
            "unique_visitors": len({u for u, _ in rows}),
            "visits_by_day": dict(sorted(by_day.items())),
            "routes_included": routed.get(s.id, 0),     # 최근 days일 동안 산책 코스에 들어간 횟수
        })
    return out


# ── 일일 보상 (코칭 완료 · 식습관 미션 성공) ─────────────────────────────
def grant_daily_reward(session: Session, user_id: str, source: str) -> dict | None:
    """source별 하루 1회 보상. 이미 받았으면 None."""
    if source not in catalog.DAILY_REWARDS:
        raise GameError(f"알 수 없는 보상: {source}")
    day = today_kst()
    if session.query(RewardLog).filter_by(user_id=user_id, date=day, source=source).first():
        return None
    item_id, qty = catalog.DAILY_REWARDS[source]
    session.add(RewardLog(user_id=user_id, date=day, source=source))
    add_item(session, user_id, item_id, qty)
    return {"source": source, "item_id": item_id, "qty": qty, **_item_public(item_id)}


def todays_rewards(session: Session, user_id: str) -> list[str]:
    rows = session.query(RewardLog).filter_by(user_id=user_id, date=today_kst()).all()
    return [r.source for r in rows]
