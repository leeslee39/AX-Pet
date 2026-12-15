"""게이미피케이션 정적 카탈로그 — 펫 16종, 아이템, 레벨 규칙.

펫 종은 페르소나의 4개 이분 축(꾸준/작심삼일 · 혼자/그룹 · 계획/즉흥 · 활동형/휴식형 해소)
조합으로 결정된다. index = consistency*8 + social*4 + planning*2 + energy.
앱(AX_RN/src/game/pets.ts)의 목록과 id·순서가 반드시 같아야 한다.
"""

# ── 펫 16종 ──────────────────────────────────────────────────────────────
# (id, 이름, 한 줄 성격) — 순서가 곧 축 조합 index.
PET_SPECIES: list[dict] = [
    {"id": "cloud_lamb",    "name": "몽실",  "trait": "느긋하게 쉬다가 마음이 동하면 움직이는 구름양"},
    {"id": "spark_ferret",  "name": "파직",  "trait": "갑자기 불붙으면 혼자 냅다 달리는 번개족제비"},
    {"id": "note_owl",      "name": "부엉",  "trait": "계획표는 완벽, 실행은 내일부터인 수첩부엉이"},
    {"id": "map_fox",       "name": "여울",  "trait": "혼자 코스를 짜서 몰래 뛰고 오는 지도여우"},
    {"id": "jelly_seal",    "name": "말랑",  "trait": "친구가 부르면 굴러가는 젤리물범"},
    {"id": "party_otter",   "name": "퐁당",  "trait": "다 같이 놀자며 판을 벌이는 파티수달"},
    {"id": "tea_panda",     "name": "다향",  "trait": "모임 일정은 챙기지만 쉬는 게 더 좋은 찻잎판다"},
    {"id": "captain_puffin","name": "퍼핀",  "trait": "단체 운동 계획을 짜고 앞장서는 대장퍼핀"},
    {"id": "moss_turtle",   "name": "이끼",  "trait": "천천히 하지만 절대 멈추지 않는 이끼거북"},
    {"id": "wind_hare",     "name": "바람",  "trait": "매일 기분 따라 다른 길로 달리는 바람토끼"},
    {"id": "clock_hedgehog","name": "똑딱",  "trait": "정해진 시간에 조용히 루틴을 지키는 시계고슴도치"},
    {"id": "summit_goat",   "name": "봉우리","trait": "혼자 목표 정상까지 차근차근 오르는 산양"},
    {"id": "bloom_koala",   "name": "꽃잎",  "trait": "친구들과 꾸준히 산책하며 수다 떠는 꽃코알라"},
    {"id": "drum_penguin",  "name": "둥둥",  "trait": "리듬 맞춰 다 같이 매일 움직이는 북치는펭귄"},
    {"id": "lantern_bear",  "name": "등불",  "trait": "모임을 꾸준히 챙기며 모두를 살피는 등불곰"},
    {"id": "comet_corgi",   "name": "혜성",  "trait": "팀 훈련표대로 매일 달리는 에너지 혜성코기"},
]
PET_IDS = [p["id"] for p in PET_SPECIES]

# ── 아이템 ───────────────────────────────────────────────────────────────
# effects: 먹였을 때 펫 스탯 변화량. 앱 src/game/items.ts 와 id 동일.
ITEMS: dict[str, dict] = {
    "basic_meal":    {"name": "기본 밥",     "kind": "food",  "effects": {"satiety": 30, "exp": 10, "affinity": 1}},
    "diet_salad":    {"name": "건강 샐러드", "kind": "food",  "effects": {"satiety": 25, "exp": 20, "affinity": 3}},
    "snack_cookie":  {"name": "쿠키",        "kind": "snack", "effects": {"satiety": 10, "exp": 5,  "affinity": 5}},
    "snack_berry":   {"name": "산딸기",      "kind": "snack", "effects": {"satiety": 8,  "exp": 15, "affinity": 3}},
    "treat_premium": {"name": "특제 간식",   "kind": "snack", "effects": {"satiety": 20, "exp": 40, "affinity": 10}},
    "exp_orb":       {"name": "경험치 구슬", "kind": "boost", "effects": {"exp": 50}},
    "toy_ball":      {"name": "공 장난감",   "kind": "toy",   "effects": {"affinity": 8}},
}

# 지도 랜덤 스팟 보상 가중치 (item_id, qty, bonus_exp, weight)
RANDOM_SPOT_TABLE: list[tuple[str, int, int, int]] = [
    ("snack_cookie", 1, 5, 40),
    ("snack_berry",  1, 5, 30),
    ("toy_ball",     1, 5, 15),
    ("exp_orb",      1, 0, 10),
    ("treat_premium", 1, 10, 5),
]

# ── 간식 스폰 (펄린 노이즈) ──────────────────────────────────────────────
# 지도를 SPAWN_STEP_M 간격으로 훑어 노이즈 값이 기준을 넘는 지점마다, 가장 가까운 보행로 위에 간식을 놓는다.
# 모든 사용자가 같은 간식을 보고, 먼저 간 사람이 가져간다. 시간대(slot)가 바뀌면 노이즈가 통째로 바뀐다.
SPAWN_STEP_M = 50              # 표본 간격
SPAWN_WAVELENGTH_M = 300       # 덩어리 크기 (클수록 넓게 몰린다)
SPAWN_THRESHOLD = 0.30         # 이 값을 넘는 표본 = 전체의 약 10% (km² 당 40개쯤)
SPAWN_RARE_THRESHOLD = 0.50    # 덩어리 한가운데 = 전체의 약 1% — 좋은 간식
SPAWN_SNAP_M = 60              # 이 거리 안에 보행로가 없으면 생기지 않는다
SPAWN_JITTER_M = 15            # 표본 위치를 조금 흔들어 격자 무늬가 보이지 않게
SPAWN_MIN_GAP_M = 25           # 같은 길 위에 너무 붙어 생기지 않게
SPAWN_SLOT_HOURS = 24          # 간식이 새로 깔리는 주기 (24 = 하루 한 번, 자정)
SPAWN_VIEW_CELLS = 2           # 지도에 보여주는 범위: 사용자 칸 ±2 (약 1.1km 사각형)
SPAWN_LAT_STEP = SPAWN_STEP_M / 111_320
SPAWN_LNG_STEP = SPAWN_STEP_M / (111_320 * 0.8)   # 한국 위도 기준 고정값
# 좋은 간식 (item_id, qty, bonus_exp, weight)
RARE_SPOT_TABLE: list[tuple[str, int, int, int]] = [
    ("treat_premium", 1, 10, 60),
    ("exp_orb", 1, 0, 40),
]
# 보통 간식 — 좋은 간식은 덩어리 한가운데에서만 나온다
COMMON_SPOT_TABLE: list[tuple[str, int, int, int]] = [
    ("snack_cookie", 1, 5, 45),
    ("snack_berry", 1, 5, 35),
    ("toy_ball", 1, 5, 20),
]

# ── 스탯 규칙 ────────────────────────────────────────────────────────────
MAX_LEVEL = 30
STAT_MAX = 100
SATIETY_DECAY_PER_HOUR = 3.0   # 포만감은 시간당 감소 (조회 시 지연 계산)
START_SATIETY = 60


# 성장 단계 (최소 레벨 오름차순) — 앱 src/game/stages.ts 와 같아야 한다.
STAGES: list[tuple[str, int]] = [
    ("egg", 1),        # 알 (종 비공개)
    ("hatching", 3),   # 반쯤 부화 — 종 공개
    ("baby", 5),
    ("adult", 15),     # 청소년 단계는 성장이 어색해 보여 제외 (2026-12-07)
]


def stage_of(level: int) -> str:
    current = STAGES[0][0]
    for name, min_level in STAGES:
        if level >= min_level:
            current = name
    return current


def exp_to_next(level: int) -> int:
    """level → level+1 에 필요한 경험치."""
    return 50 + level * 50


# ── 지도 스팟 규칙 ───────────────────────────────────────────────────────
CELL_LAT = 0.002     # 약 220m
CELL_LNG = 0.0025    # 위도 37° 기준 약 220m
SPOTS_PER_CELL = 2
VIEW_CELL_RADIUS = 1  # 사용자 셀 기준 ±1 → 3x3 셀

# ── 산책 규칙 ────────────────────────────────────────────────────────────
# 걷는 1분마다(실제로 이동한 시간만 센다) 경험치·친밀도가 오르고 포만감이 내려간다.
WALK_EXP_PER_MIN = 2            # 분당 경험치 (코스 밖)
WALK_SATIETY_PER_MIN = 0.5      # 분당 포만감 감소 — 걸으면 배가 고파진다 (평소 감소는 시간당 3)
WALK_MIN_SPEED_MPS = 0.5        # 이보다 느린 구간은 걸은 시간을 거리로 환산해 깎는다 (제자리 버티기 방지)
WALK_ROUTE_MULTIPLIER = 5       # 산책 코스 위에서는 경험치 배수
WALK_ROUTE_TOLERANCE_M = 30     # 코스 선에서 이만큼 안이면 '코스 위'
WALK_ROUTE_BONUS_LAPS = 1.1     # 하루에 배수를 받는 거리 = 코스 길이 × 이 값 (한 바퀴)
WALK_AFFINITY_EVERY_S = 300     # 걸은 시간 5분마다 친밀도 +1 (분당 0.2)
WALK_AFFINITY_DAILY_CAP = 10    # 걷기로 얻는 친밀도 하루 상한 (이벤트 보상은 별도)
WALK_DAILY_CAP_M = 10_000       # 하루에 보상으로 인정하는 거리
WALK_MAX_SPEED_MPS = 3.4        # 약 12km/h — 이보다 빠르면 차량으로 본다 (가벼운 달리기는 인정)
WALK_MIN_STEP_M = 8             # 이보다 짧은 이동은 GPS 떨림으로 보고 무시
WALK_MAX_GAP_S = 180            # 위치 보고가 이만큼 끊기면 그 사이 이동은 인정하지 않는다
WALK_STEP_CHECK_MIN_M = 300     # 걸음 수 대조를 하는 최소 거리
WALK_MAX_STRIDE_M = 1.5         # 걸음당 이동 거리가 이보다 길면 의심 표시
WALK_ROUTE_MIN_M, WALK_ROUTE_MAX_M = 500, 5000
WALK_ROUTE_UNDER, WALK_ROUTE_OVER = 0.85, 1.35   # 목표 대비 허용 범위
WALK_ROUTE_MAX_CAFES = 5
WALK_CAFE_REACH = 0.35          # 출발점에서 목표 거리의 이 비율 안에 있는 카페만 후보
WALK_CAFE_SNAP_M = 100          # 카페가 보행로에서 이보다 멀면 코스에 넣지 않는다
WALK_START_SNAP_M = 300

# ── 산책로 (펄린 노이즈) ─────────────────────────────────────────────────
# 노이즈가 기준을 넘는 지역 안의 무작위 지점에 순환 산책로가 생긴다. 주기는 간식과 같다(SPAWN_SLOT_HOURS).
TRAIL_CELL_M = 400              # 칸마다 후보 하나
TRAIL_WAVELENGTH_M = 600        # 덩어리 크기
TRAIL_THRESHOLD = 0.25          # 반경 1.1km 안에 평균 3~4개, 하나도 없을 확률 약 2%
TRAIL_MIN_M, TRAIL_MAX_M = 600, 1500
TRAIL_LENGTH_TOLERANCE = 0.4    # 목표 길이와 이만큼(비율) 넘게 다르면 버린다
TRAIL_VIEW_M = 1100             # 지도에 보여주는 범위
TRAIL_START_M = 30              # 이 안으로 오면 앱이 산책을 시작한다
TRAIL_START_SLACK_M = 30        # 서버 확인 때 GPS 오차로 더 봐주는 거리
TRAIL_DONE_RATIO = 0.5          # 길이의 이만큼 걷고 마치면 그날 그 사용자 지도에서 사라진다

# 길 위 이벤트 — 코스를 걷다 지점을 지나면 발동 (weight 는 추첨 가중치)
WALK_EVENT_EVERY_M = 200        # 이 거리마다 하나꼴 (400 이면 1km 산책로에 2개뿐이라 미니게임까지 못 가고 끝났다)
WALK_EVENT_EDGE_M = 80          # 출발·도착 근처는 비운다
WALK_EVENT_RADIUS_M = 25
WALK_EVENTS: list[dict] = [
    {"id": "found_berry",  "title": "풀숲의 산딸기",   "message": "풀숲에서 산딸기를 찾아냈어요!",
     "item_id": "snack_berry", "qty": 1, "weight": 30},
    {"id": "found_cookie", "title": "떨어진 쿠키",     "message": "벤치 밑에서 쿠키를 물어 왔어요!",
     "item_id": "snack_cookie", "qty": 1, "weight": 25},
    {"id": "butterfly",    "title": "나비 발견",       "message": "나비를 쫓아 신나게 뛰어다녔어요.",
     "affinity": 2, "weight": 20},
    {"id": "tailwind",     "title": "기분 좋은 바람",  "message": "바람을 타고 발걸음이 가벼워졌어요.",
     "exp": 20, "weight": 18},
    {"id": "new_friend",   "title": "산책 친구",       "message": "지나가던 친구와 인사를 나눴어요.",
     "affinity": 1, "exp": 10, "weight": 12},
    {"id": "shiny",        "title": "반짝이는 것",     "message": "반짝이는 구슬을 발견했어요!",
     "item_id": "exp_orb", "qty": 1, "weight": 5},
]
WALK_EVENT_BY_ID = {e["id"]: e for e in WALK_EVENTS}

# 미니게임 — 이벤트 지점 몇 개 중 하나에서 펫이 놀자고 한다. 결과는 별 0~3개.
# 모두 앱 화면에서 손으로 하는 게임이고(mode=client) 앱이 별 개수를 보고한다. 걸으며 화면을 보면 위험하므로
# 멈춰 섰을 때만 시작한다(needs_stop). limit_s 는 제안받은 순간부터, min_s 보다 빨리 끝난 결과는 받지 않는다.
WALK_GAME_EVERY = 2   # 첫 이벤트부터 하나 걸러 하나가 미니게임 — 걷기 시작하고 1~2백 m 안에 처음 만난다
_SCREEN_GAME = {"mode": "client", "needs_stop": True, "limit_s": 180}
MINIGAMES: list[dict] = [
    {"id": "dash", "title": "장애물 달리기", "min_s": 15, **_SCREEN_GAME,
     "intro": "{pet}이(가) 장애물 달리기를 하재요! 잠깐 멈춰서 같이 뛰어 볼까요?"},
    {"id": "hide", "title": "숨바꼭질", "min_s": 8, **_SCREEN_GAME,
     "intro": "{pet}이(가) 덤불에 숨을 준비를 해요. 눈을 크게 뜨고 찾아 주세요!"},
    {"id": "rhythm", "title": "리듬 댄스", "min_s": 15, **_SCREEN_GAME,
     "intro": "신나는 노래가 들려요! {pet}와(과) 박자를 맞춰 춤춰 볼까요?"},
    {"id": "freeze", "title": "무궁화 꽃이 피었습니다", "min_s": 5, **_SCREEN_GAME,
     "intro": "{pet}이(가) 술래를 하겠대요. 들키지 않고 다가갈 수 있을까요?"},
    {"id": "fetch", "title": "공 던지기", "min_s": 5, **_SCREEN_GAME,
     "intro": "{pet}이(가) 공을 물고 왔어요. 세 번만 던져 주세요!"},
    {"id": "catch", "title": "간식 받아먹기", "min_s": 5, **_SCREEN_GAME,
     "intro": "{pet}이(가) 간식을 받아먹겠다고 폴짝폴짝 뛰어요!"},
]
# 걸은 위치로 서버가 판정하는 게임 — 지금은 제안하지 않는다. MINIGAMES 로 옮기면 다시 나온다.
#   pace: 정해진 거리를 빨리 걷기, seek: 코스 앞쪽에 숨은 펫 찾기. stars_s = [별3, 별2, 별1] 제한 시간(초)
LOCATION_GAMES: list[dict] = [
    {"id": "race", "title": "달리기 시합", "mode": "pace", "needs_stop": False,
     "intro": "{pet}이(가) 저 앞까지 누가 빨리 가나 해 보재요! 100m를 빠르게 걸어 보세요.",
     "distance_m": 100, "limit_s": 120, "stars_s": [45, 60, 80]},
    {"id": "seek", "title": "숨바꼭질", "mode": "seek", "needs_stop": False,
     "intro": "{pet}이(가) 코스 앞쪽 어딘가에 숨었어요. 길을 따라가며 찾아 주세요!",
     "ahead_m": [60, 120], "radius_m": 15, "limit_s": 180, "stars_s": [60, 100, 150]},
]
MINIGAME_BY_ID = {g["id"]: g for g in MINIGAMES + LOCATION_GAMES}
# 별 개수별 보상 — 같이 논 것이니 친밀도가 중심. 시간 초과·포기는 보상 없음.
WALK_GAME_REWARDS: dict[int, dict] = {
    0: {"exp": 5},
    1: {"exp": 15, "affinity": 1},
    2: {"exp": 30, "affinity": 2},
    3: {"exp": 50, "affinity": 3, "item_id": "snack_berry", "qty": 1},
}

# 일일 보상(코칭·식습관 미션) — source → (item_id, qty)
DAILY_REWARDS: dict[str, tuple[str, int]] = {
    "coaching": ("basic_meal", 2),
    "diet":     ("diet_salad", 1),
}
