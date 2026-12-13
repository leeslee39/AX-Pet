import sqlite3

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
from app.config import settings
from app.graph.state import AgentState
from app.graph.edges import route_by_session, route_after_counsel
from app.agents.persona_agent import persona_agent_node
from app.agents.coach_agent import coach_agent_node
from app.agents.counsel_agent import counsel_agent_node
from app.trace.tracer import traced_node


def _build_checkpointer() -> SqliteSaver:
    """대화 상태를 thread_id별로 영속화하는 SQLite 체크포인터.

    check_same_thread=False: graph.invoke가 스레드풀(run_in_executor)에서 실행되므로
    커넥션을 스레드 간 공유해야 한다.
    """
    conn = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def build_graph() -> StateGraph:
    builder = StateGraph(AgentState)

    builder.add_node("persona_agent", traced_node("persona_agent", persona_agent_node))
    builder.add_node("coach_agent", traced_node("coach_agent", coach_agent_node))
    builder.add_node("counsel_agent", traced_node("counsel_agent", counsel_agent_node))

    builder.add_conditional_edges(
        START,
        route_by_session,
        {
            "persona_agent": "persona_agent",
            "coach_agent": "coach_agent",
            "counsel_agent": "counsel_agent",
        },
    )

    builder.add_edge("persona_agent", END)
    builder.add_edge("coach_agent", END)

    # 상담 → (코칭 재조정 필요 시) 코치 협업, 아니면 종료
    builder.add_conditional_edges(
        "counsel_agent",
        route_after_counsel,
        {"coach_agent": "coach_agent", "__end__": END},
    )

    return builder.compile(checkpointer=_build_checkpointer())


graph = build_graph()
