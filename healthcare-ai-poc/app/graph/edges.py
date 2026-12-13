from app.graph.state import AgentState

_ROUTE: dict[str, str] = {
    "onboarding": "persona_agent",
    "daily_coaching": "coach_agent",
    "counseling": "counsel_agent",
}


def route_by_session(state: AgentState) -> str:
    return _ROUTE.get(state["session_type"], "counsel_agent")


def route_after_counsel(state: AgentState) -> str:
    """상담 후 협업 라우팅: 코칭 재조정이 필요하면 coach_agent로, 아니면 종료.

    counsel_agent가 next_node="coach_agent"를 설정하면 그래프 안에서
    코치 에이전트로 이어져 양방향 루프가 엣지로 표현된다.
    """
    return "coach_agent" if state.get("next_node") == "coach_agent" else "__end__"
