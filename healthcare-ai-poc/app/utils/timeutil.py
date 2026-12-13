"""KST(Asia/Seoul, UTC+9) 시간 헬퍼.

이 서비스는 한국 단일 지역용이므로 모든 시각·날짜를 KST 기준으로 다룬다.
서버 프로세스 타임존과 무관하게 항상 KST를 반환하도록 datetime.now(KST)를 사용한다.
DB 컬럼은 naive DateTime이므로 tzinfo를 제거한 naive KST 값을 저장한다.
"""
from datetime import datetime, date, timezone, timedelta

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """tz-naive KST 현재 시각 (DB DateTime 컬럼 기본값용)."""
    return datetime.now(KST).replace(tzinfo=None)


def today_kst() -> date:
    """KST 기준 오늘 날짜."""
    return datetime.now(KST).date()
