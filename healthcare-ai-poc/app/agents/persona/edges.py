from langgraph.graph import END
from .state import PersonaAgentState, MAX_FOLLOWUP, REQUIRED_FIELDS


def route_initial(state: PersonaAgentState) -> str:
    """LLM 없이 assistant 메시지 수로 분기.
    base 질문(7개) 미완 → base_interview 즉시 응답
    base 완료 → extract(LLM) 실행 후 followup/synthesize
    """
    n_assistant = sum(1 for m in state["messages"] if m["role"] == "assistant")
    if n_assistant < len(REQUIRED_FIELDS):
        return "base_interview"
    return "extract"


def route_by_phase(state: PersonaAgentState) -> str:
    """extract 이후: followup 또는 synthesize."""
    if not state.get("followup_complete") and state.get("followup_count", 0) < MAX_FOLLOWUP:
        return "followup"
    return "synthesize"


def route_after_followup(state: PersonaAgentState) -> str:
    if state.get("followup_complete"):
        return "synthesize"
    return END
