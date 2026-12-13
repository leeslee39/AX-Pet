"""자율 개입 억제 게이트(C-1) — 정당한 휴식 사유로 오발동을 막는지 검증.

DB 무관 순수 로직(페르소나 파싱 + 이행 끊김 판정)만 테스트한다."""
from datetime import date, timedelta

from app.agents.coach_agent import (
    _scheduled_rest_dates, _active_injury, _adherence_gap,
)


# ── 페르소나 일정 파싱 ──
def test_scheduled_rest_dates_parses_and_ignores_malformed():
    persona = (
        "동기 유형: 건강형\n"
        "[일정 특이사항 2026-06-03] 출장으로 운동 어려움\n"
        "[일정 특이사항 2026-06-05] 회식\n"
        "[일정 특이사항 9999-99-99] 깨진 날짜\n"
    )
    dates = _scheduled_rest_dates(persona)
    assert date(2026, 6, 3) in dates and date(2026, 6, 5) in dates
    assert len(dates) == 2  # 깨진 날짜는 무시


# ── 활성 부상 판정(완치는 제외) ──
def test_active_injury_unhealed():
    persona = "[부상 기록 2026-05-28] 부위: 무릎, 증상: 통증"
    assert _active_injury(persona) == "무릎"


def test_active_injury_healed_returns_none():
    persona = (
        "[부상 기록 2026-05-20] 부위: 발목, 증상: 삠\n"
        "[부상 완치 2026-05-30] 부위: 발목\n"
    )
    assert _active_injury(persona) is None


def test_active_injury_none():
    assert _active_injury("동기 유형: 건강형\n건강 상태: 특이사항 없음") is None


# ── 이행 끊김 판정(일정으로 설명되는 날 제외) ──
def _days(n):
    return [date.today() - timedelta(days=i) for i in range(1, n + 1)]


def test_gap_fires_when_all_inactive_no_schedule():
    plan_days = [(d, False) for d in _days(3)]
    fired, n = _adherence_gap(plan_days, set())
    assert fired and n == 3


def test_gap_suppressed_when_schedule_explains_enough():
    d = _days(3)
    # 3일 무활동 중 1일만 설명되면 설명불가 2일 < 3 → 억제
    fired, n = _adherence_gap([(x, False) for x in d], {d[0]})
    assert not fired and n == 2


def test_gap_fires_when_unexplained_still_three():
    d = _days(5)
    # 5일 무활동, 2일 일정 → 설명불가 3일 → 발동
    fired, n = _adherence_gap([(x, False) for x in d], {d[0], d[1]})
    assert fired and n == 3


def test_gap_no_fire_when_any_engaged():
    d = _days(4)
    plan_days = [(d[0], True)] + [(x, False) for x in d[1:]]
    fired, n = _adherence_gap(plan_days, set())
    assert not fired and n == 0


def test_gap_no_fire_below_min_days():
    plan_days = [(d, False) for d in _days(2)]
    fired, n = _adherence_gap(plan_days, set())
    assert not fired
