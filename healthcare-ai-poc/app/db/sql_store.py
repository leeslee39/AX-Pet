from datetime import datetime, date as date_type
from sqlalchemy import (
    create_engine, Column, String, Integer, Float, Text,
    DateTime, Date, ForeignKey, UniqueConstraint, inspect, text,
)
from sqlalchemy.orm import DeclarativeBase, Session
from app.config import settings
from app.utils.timeutil import now_kst

engine = create_engine(f"sqlite:///{settings.sqlite_path}", echo=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    user_id    = Column(String, primary_key=True)
    name       = Column(String, nullable=False)
    age        = Column(Integer)
    gender     = Column(String)
    created_at = Column(DateTime, default=now_kst)


class UserToken(Base):
    """사용자 API 토큰. 원문은 앱(키체인)에만 있고 서버에는 SHA-256 해시만 둔다."""
    __tablename__ = "user_tokens"
    user_id    = Column(String, ForeignKey("users.user_id"), primary_key=True)
    token_hash = Column(String, nullable=False, unique=True)
    created_at = Column(DateTime, default=now_kst)


class ExerciseGoal(Base):
    __tablename__ = "exercise_goals"
    id           = Column(Integer, primary_key=True, autoincrement=True)
    user_id      = Column(String, ForeignKey("users.user_id"), nullable=False)
    goal_type    = Column(String, nullable=False)
    target_value = Column(Float)
    set_date     = Column(Date)


class DailyStats(Base):
    __tablename__ = "daily_stats"
    __table_args__ = (UniqueConstraint("user_id", "date"),)
    id                = Column(Integer, primary_key=True, autoincrement=True)
    user_id           = Column(String, ForeignKey("users.user_id"), nullable=False)
    date              = Column(Date, nullable=False)
    step_count        = Column(Integer, default=0)
    active_minutes    = Column(Integer, default=0)
    sedentary_minutes = Column(Integer, default=0)
    heart_rate_avg    = Column(Float)
    sleep_hours       = Column(Float)


class CoachingHistory(Base):
    __tablename__ = "coaching_history"
    id                = Column(Integer, primary_key=True, autoincrement=True)
    user_id           = Column(String, ForeignKey("users.user_id"), nullable=False)
    date              = Column(Date, nullable=False)
    plan_json         = Column(Text)
    completion_status = Column(String, default="pending")
    created_at        = Column(DateTime, default=now_kst)


class CounselingHistory(Base):
    __tablename__ = "counseling_history"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(String, ForeignKey("users.user_id"), nullable=False)
    timestamp     = Column(DateTime, default=now_kst)
    message       = Column(Text)
    response      = Column(Text)
    rating        = Column(Integer)
    feedback_json = Column(Text)   # 코치 전달용 구조화 피드백 (function-calling 결과)


class LocationHistory(Base):
    __tablename__ = "location_history"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(String, ForeignKey("users.user_id"), nullable=False)
    lat           = Column(Float, nullable=False)
    lng           = Column(Float, nullable=False)
    address       = Column(String)        # 역지오코딩 주소 (앱에서 전송)
    activity_type = Column(String)        # "walking" | "running" | "gym" | 기타
    recorded_at   = Column(DateTime, default=now_kst)


class LongTermGoal(Base):
    __tablename__ = "long_term_goals"
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(String, ForeignKey("users.user_id"), nullable=False)
    goal_type     = Column(String, nullable=False)   # "weight_loss" | "muscle_gain" | "endurance" | "custom"
    description   = Column(Text, nullable=False)     # 사용자 원문 목표
    target_value  = Column(Float)                    # 목표 수치 (예: 65 — kg)
    current_value = Column(Float)                    # 시작 시 현재 수치
    unit          = Column(String)                   # "kg" | "%" | "분" 등
    target_date   = Column(Date)                     # 목표 달성 희망 일자
    status        = Column(String, default="active") # "active" | "completed" | "paused"
    created_at    = Column(DateTime, default=now_kst)


class DietMissionLog(Base):
    """식습관 미션 사진 인증 결과 — 하루 1건(user_id+date 유니크), 재촬영 시 갱신."""
    __tablename__ = "diet_mission_log"
    __table_args__ = (UniqueConstraint("user_id", "date"),)
    id            = Column(Integer, primary_key=True, autoincrement=True)
    user_id       = Column(String, ForeignKey("users.user_id"), nullable=False)
    date          = Column(Date, nullable=False)
    category      = Column(String)                    # 미션 카테고리 키 (vegetables 등)
    title         = Column(String)                    # 미션 제목
    status        = Column(String, default="pending") # "success" | "fail" | "pending"
    detected_food = Column(String)                    # 비전 모델이 인식한 음식
    confidence    = Column(Float)                     # 판정 확신도 0~1
    reason        = Column(Text)                       # 사용자에게 보여줄 판정 사유
    attempts      = Column(Integer, default=0)         # 재촬영 횟수
    image_path    = Column(String)                    # 저장된 사진 경로
    updated_at    = Column(DateTime, default=now_kst, onupdate=now_kst)


class GoalProgress(Base):
    __tablename__ = "goal_progress"
    id          = Column(Integer, primary_key=True, autoincrement=True)
    goal_id     = Column(Integer, ForeignKey("long_term_goals.id"), nullable=False)
    user_id     = Column(String, ForeignKey("users.user_id"), nullable=False)
    value       = Column(Float, nullable=False)      # 오늘 측정값
    note        = Column(Text)                       # 추가 메모
    recorded_at = Column(DateTime, default=now_kst)


def init_db():
    import app.game.models  # noqa: F401 — 게임 테이블을 메타데이터에 등록
    Base.metadata.create_all(engine)
    _migrate_add_columns()
    with engine.begin() as conn:   # 공유 간식(n:)은 스팟당 수령 기록이 하나만 — 동시에 눌러도 한 명만 받는다
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_spot_claims_shared "
                          "ON spot_claims(spot_id) WHERE spot_id LIKE 'n:%'"))
        # 운영자 이벤트 간식(e:)도 선착순 — 동시에 눌러도 한 명만
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_spot_claims_event "
                          "ON spot_claims(spot_id) WHERE spot_id LIKE 'e:%'"))


def _migrate_add_columns():
    """기존 SQLite 파일에 누락된 컬럼을 안전하게 추가 (additive only)."""
    inspector = inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("counseling_history")}
    if "feedback_json" not in existing:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE counseling_history ADD COLUMN feedback_json TEXT"))
    if "trail_id" not in {c["name"] for c in inspector.get_columns("walk_routes")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE walk_routes ADD COLUMN trail_id VARCHAR"))


def get_session() -> Session:
    return Session(engine)
