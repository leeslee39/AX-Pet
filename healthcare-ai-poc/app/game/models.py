"""게이미피케이션 테이블 — 펫, 인벤토리, 스폰서(광고) 스팟, 스팟 수령 기록, 일일 보상 기록.

랜덤 스팟은 (user_id, 날짜, 지도 셀)로 결정론적으로 생성하므로 테이블에 저장하지 않고,
수령 기록(SpotClaim)만 남긴다. 스폰서 스팟은 SponsoredSpot에 저장한다.
"""
from sqlalchemy import Column, String, Integer, Float, Text, DateTime, Date, ForeignKey, UniqueConstraint

from app.db.sql_store import Base
from app.utils.timeutil import now_kst


class Pet(Base):
    __tablename__ = "pets"
    user_id            = Column(String, ForeignKey("users.user_id"), primary_key=True)
    species            = Column(String, nullable=False)   # catalog.PET_SPECIES id
    nickname           = Column(String)                   # 사용자가 붙인 이름 (없으면 종 기본 이름)
    axes_json          = Column(Text)                     # 부화 근거 축 판정 결과
    level              = Column(Integer, default=1)
    exp                = Column(Integer, default=0)       # 현재 레벨 내 경험치
    affinity           = Column(Integer, default=0)       # 친밀도 0~100
    satiety            = Column(Float, default=60)        # 포만감 0~100 (지연 감소)
    satiety_updated_at = Column(DateTime, default=now_kst)
    hatched_at         = Column(DateTime, default=now_kst)


class StoredPet(Base):
    """다 키운(성체) 펫 보관함. pets 테이블에는 지금 키우는 한 마리만 둔다.

    보관함에는 성체만 들어간다 — 키우는 펫이 성체가 되어야 다음 펫을 들이거나 교대할 수 있기 때문.
    보관 중에는 포만감이 줄지 않는다.
    """
    __tablename__ = "pet_collection"
    id         = Column(Integer, primary_key=True, autoincrement=True)
    user_id    = Column(String, ForeignKey("users.user_id"), nullable=False)
    species    = Column(String, nullable=False)
    nickname   = Column(String)
    axes_json  = Column(Text)
    level      = Column(Integer, default=1)
    exp        = Column(Integer, default=0)
    affinity   = Column(Integer, default=0)
    satiety    = Column(Float, default=60)
    hatched_at = Column(DateTime)
    stored_at  = Column(DateTime, default=now_kst)


class InventoryItem(Base):
    __tablename__ = "inventory"
    __table_args__ = (UniqueConstraint("user_id", "item_id"),)
    id      = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.user_id"), nullable=False)
    item_id = Column(String, nullable=False)
    qty     = Column(Integer, default=0)


class SponsoredSpot(Base):
    """광고 스팟 — 광고주가 지정한 위치에 보상을 뿌린다 (모든 사용자 공용, 1인 1회 수령)."""
    __tablename__ = "sponsored_spots"
    id         = Column(Integer, primary_key=True, autoincrement=True)
    lat        = Column(Float, nullable=False)
    lng        = Column(Float, nullable=False)
    sponsor    = Column(String, nullable=False)   # 광고주 이름
    title      = Column(String, nullable=False)   # 지도에 보일 제목
    message    = Column(Text)                     # 수령 시 보여줄 광고 문구
    item_id    = Column(String, nullable=False)
    qty        = Column(Integer, default=1)
    bonus_exp  = Column(Integer, default=0)
    starts_at  = Column(DateTime)
    ends_at    = Column(DateTime)
    created_at = Column(DateTime, default=now_kst)


class SpotClaim(Base):
    __tablename__ = "spot_claims"
    __table_args__ = (UniqueConstraint("user_id", "spot_id"),)
    id         = Column(Integer, primary_key=True, autoincrement=True)
    user_id    = Column(String, ForeignKey("users.user_id"), nullable=False)
    spot_id    = Column(String, nullable=False)   # "r:<date>:<cx>:<cy>:<k>" | "s:<id>"
    claimed_at = Column(DateTime, default=now_kst)


class OsmTile(Base):
    """OSM 보행로 캐시 — 타일(약 1.1km) 단위. status: ok | error"""
    __tablename__ = "osm_tiles"
    tx         = Column(Integer, primary_key=True)
    ty         = Column(Integer, primary_key=True)
    status     = Column(String, nullable=False)
    fetched_at = Column(DateTime)
    ways_json  = Column(Text)


class Trail(Base):
    """노이즈로 생긴 산책로 — 모두가 공유. 길이 없는 자리는 polyline_json 이 비어 있다."""
    __tablename__ = "trails"
    trail_id      = Column(String, primary_key=True)   # "t:<slot>:<i>:<j>"
    slot          = Column(String, nullable=False)
    lat           = Column(Float, nullable=False)      # 씨앗 지점
    lng           = Column(Float, nullable=False)
    length_m      = Column(Float)
    polyline_json = Column(Text)
    events_json   = Column(Text)
    created_at    = Column(DateTime, default=now_kst)


class WalkRoute(Base):
    """생성된 산책 코스 — 그날 가장 최근 것이 유효."""
    __tablename__ = "walk_routes"
    id               = Column(Integer, primary_key=True, autoincrement=True)
    user_id          = Column(String, ForeignKey("users.user_id"), nullable=False)
    trail_id         = Column(String)                 # 산책로에서 시작한 코스면 그 id
    date             = Column(Date, nullable=False)
    start_lat        = Column(Float, nullable=False)
    start_lng        = Column(Float, nullable=False)
    target_m         = Column(Float)
    length_m         = Column(Float)
    polyline_json    = Column(Text, nullable=False)   # [[lat,lng], ...]
    cafes_json       = Column(Text)                   # 경유하는 광고 스팟
    events_json      = Column(Text)                   # 길 위 이벤트 지점
    events_done_json = Column(Text)                   # 이미 발동한 이벤트 idx
    created_at       = Column(DateTime, default=now_kst)


class WalkSession(Base):
    __tablename__ = "walk_sessions"
    id             = Column(Integer, primary_key=True, autoincrement=True)
    user_id        = Column(String, ForeignKey("users.user_id"), nullable=False)
    route_id       = Column(Integer, ForeignKey("walk_routes.id"))
    date           = Column(Date, nullable=False)
    started_at     = Column(DateTime, nullable=False)
    ended_at       = Column(DateTime)
    last_lat       = Column(Float)
    last_lng       = Column(Float)
    last_at        = Column(DateTime)
    dist_m         = Column(Float, default=0)     # 보상으로 인정한 거리
    on_route_m     = Column(Float, default=0)     # 그중 배수를 받은 거리
    exp_given      = Column(Integer, default=0)
    affinity_given = Column(Integer, default=0)
    exp_carry      = Column(Float, default=0)     # 아직 지급하지 않은 소수점 경험치
    aff_carry_s    = Column(Float, default=0)     # 친밀도로 아직 바꾸지 않은 걸은 시간(초)
    walk_s         = Column(Float, default=0)     # 실제로 걸은 시간(초)
    steps          = Column(Integer)              # 앱이 종료 때 보낸 걸음 수
    suspicious     = Column(Integer, default=0)   # 걸음 수와 거리가 안 맞음


class WalkGame(Base):
    """산책 중 미니게임 한 판. reason: done | timeout | gave_up | abandoned"""
    __tablename__ = "walk_games"
    id           = Column(Integer, primary_key=True, autoincrement=True)
    user_id      = Column(String, ForeignKey("users.user_id"), nullable=False)
    session_id   = Column(Integer, ForeignKey("walk_sessions.id"), nullable=False)
    route_id     = Column(Integer, ForeignKey("walk_routes.id"))
    event_idx    = Column(Integer)
    game         = Column(String, nullable=False)     # catalog.MINIGAMES id
    started_at   = Column(DateTime, nullable=False)
    finished_at  = Column(DateTime)
    start_dist_m = Column(Float, default=0)           # 시작 때 세션 누적 거리 (달리기 시합 판정용)
    target_lat   = Column(Float)                      # 숨바꼭질에서 펫이 숨은 곳
    target_lng   = Column(Float)
    stars        = Column(Integer)
    reason       = Column(String)


class RewardLog(Base):
    """코칭 완료·식습관 미션 성공 등 일일 보상 — (user, date, source) 1회."""
    __tablename__ = "game_reward_log"
    __table_args__ = (UniqueConstraint("user_id", "date", "source"),)
    id         = Column(Integer, primary_key=True, autoincrement=True)
    user_id    = Column(String, ForeignKey("users.user_id"), nullable=False)
    date       = Column(Date, nullable=False)
    source     = Column(String, nullable=False)
    created_at = Column(DateTime, default=now_kst)
