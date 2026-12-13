"""
걸음수 + 최근 7일 PGHD 패턴 기반 활동 강도 참고값 생성.
이 분류 결과는 에이전트에 참고용으로만 전달되며,
LLM이 페르소나·상담 피드백·부상 이력을 종합해 최종 판단합니다.
"""

from __future__ import annotations

from app.db.sql_store import DailyStats


LEVELS = ["생활 밀착형", "경량 루틴", "중강도"]


def _classify(avg_steps: float, yesterday_done: bool) -> str:
    if avg_steps < 3000:
        level = "생활 밀착형"
    elif avg_steps >= 7000:
        level = "중강도"
    else:
        level = "경량 루틴"

    # 전날 미수행 시 한 단계 하향
    if not yesterday_done:
        idx = LEVELS.index(level)
        level = LEVELS[max(0, idx - 1)]

    return level


def get_activity_level_hint(stats: list[DailyStats]) -> str:
    """
    최근 PGHD 통계 목록을 받아 활동 강도 참고값을 문자열로 반환.
    stats가 없으면 '데이터 부족'을 반환.
    """
    if not stats:
        return "데이터 부족 (강도 자율 판단)"

    sorted_stats = sorted(stats, key=lambda s: s.date)
    avg_steps = sum(s.step_count or 0 for s in sorted_stats) / len(sorted_stats)

    yesterday_done = False
    if len(sorted_stats) >= 2:
        prev = sorted_stats[-2]
        yesterday_done = bool(prev.step_count and prev.step_count >= 3000)
    elif len(sorted_stats) == 1:
        yesterday_done = bool(sorted_stats[0].step_count and sorted_stats[0].step_count >= 3000)

    level = _classify(avg_steps, yesterday_done)
    return (
        f"{level} "
        f"(평균 걸음수 {avg_steps:.0f}보, "
        f"전날 활동 {'있음' if yesterday_done else '없음'})"
    )
