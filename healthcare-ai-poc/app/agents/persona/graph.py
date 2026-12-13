from langgraph.graph import StateGraph, START, END
from .state import PersonaAgentState
from .nodes import (
    extract_node, base_interview_node, followup_node,
    synthesize_node, save_node,
)
from .edges import route_initial, route_by_phase, route_after_followup


def build_persona_subgraph():
    builder = StateGraph(PersonaAgentState)

    builder.add_node("base_interview", base_interview_node)
    builder.add_node("extract", extract_node)
    builder.add_node("followup", followup_node)
    builder.add_node("synthesize", synthesize_node)
    builder.add_node("save", save_node)

    # base 질문 중에는 LLM 호출 없이 즉시 응답
    builder.add_conditional_edges(
        START,
        route_initial,
        {"base_interview": "base_interview", "extract": "extract"},
    )
    builder.add_edge("base_interview", END)

    # base 완료 후부터 extract 실행
    builder.add_conditional_edges(
        "extract",
        route_by_phase,
        {"followup": "followup", "synthesize": "synthesize"},
    )
    builder.add_conditional_edges(
        "followup",
        route_after_followup,
        {"synthesize": "synthesize", END: END},
    )
    builder.add_edge("synthesize", "save")
    builder.add_edge("save", END)

    return builder.compile()
