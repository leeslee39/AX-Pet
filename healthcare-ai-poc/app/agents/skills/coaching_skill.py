"""코칭 스킬 — coach_agent_node를 호출해 플랜을 재생성한다."""
from app.agents.skills.base import SkillResult

name = "coaching"
description = "사용자 상태 변화(부상·피로·일정 변경 등)에 따라 코칭 플랜 재생성"
keywords: list[str] = []  # 마커(코칭_재생성:)로만 트리거, 자동 실행 없음


def run(user_id: str, reason: str = "", state: dict | None = None, **kwargs) -> SkillResult:
    try:
        from app.agents.coach_agent import coach_agent_node
        from app.utils.streaming import _event_writer

        coaching_state = {
            **(state or {}),
            "user_id": user_id,
            "counsel_feedback": f"특이사항: {reason}" if reason else None,
        }
        tok = _event_writer.set(None)
        try:
            coach_agent_node(coaching_state)
        finally:
            _event_writer.reset(tok)

        return SkillResult(name=name, content=f"코칭 재생성 완료: {reason}")
    except Exception as e:
        return SkillResult(name=name, content="", error=str(e))
