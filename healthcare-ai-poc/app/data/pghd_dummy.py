import random
from datetime import date, timedelta
from app.db.sql_store import get_session, DailyStats

PATTERNS = {
    "sedentary": {
        "step_range": (2000, 5000),
        "active_range": (5, 20),
        "sedentary_range": (480, 600),
    },
    "moderate": {
        "step_range": (5000, 9000),
        "active_range": (20, 45),
        "sedentary_range": (360, 480),
    },
    "active": {
        "step_range": (9000, 14000),
        "active_range": (45, 90),
        "sedentary_range": (240, 360),
    },
}


def generate_daily_pghd(user_id: str, target_date: date, pattern: str = "sedentary") -> dict:
    p = PATTERNS.get(pattern, PATTERNS["sedentary"])
    return {
        "user_id": user_id,
        "date": target_date,
        "step_count": random.randint(*p["step_range"]),
        "active_minutes": random.randint(*p["active_range"]),
        "sedentary_minutes": random.randint(*p["sedentary_range"]),
        "heart_rate_avg": round(random.uniform(62.0, 85.0), 1),
        "sleep_hours": round(random.uniform(5.0, 8.5), 1),
    }


def seed_pghd(user_id: str, days: int = 7, pattern: str = "sedentary"):
    """지정 user_id에 days일치 더미 PGHD를 삽입(upsert)한다."""
    session = get_session()
    today = date.today()
    for i in range(days, 0, -1):
        target_date = today - timedelta(days=i)
        data = generate_daily_pghd(user_id, target_date, pattern)
        existing = (
            session.query(DailyStats)
            .filter_by(user_id=user_id, date=target_date)
            .first()
        )
        if existing:
            for k, v in data.items():
                setattr(existing, k, v)
        else:
            session.add(DailyStats(**data))
    session.commit()
    session.close()
    print(f"[PGHD] {user_id} — {days}일치 더미 데이터 삽입 완료 (패턴: {pattern})")


if __name__ == "__main__":
    from app.db.sql_store import init_db
    init_db()
    seed_pghd("user_001", days=7, pattern="sedentary")
