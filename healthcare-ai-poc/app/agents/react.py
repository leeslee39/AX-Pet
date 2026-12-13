"""공용 ReAct 도구 루프 — LangGraph ToolNode + 조건부 엣지.

모델이 read 도구(pghd/gps/guideline)를 *관찰 기반으로 반복* 호출해 컨텍스트를 수집한다.
"PGHD 보니 부족 → 가이드라인도 찾아봐" 같은 연쇄 추론이 가능하다.

counsel(일반 상담)·coach가 공유한다. 기존 gather_context_react(raw httpx 단발 루프)를 대체.

설계:
    START → model → tools_condition → {tools → model (재귀) | END}
- model: ChatOllama(question_model).bind_tools — 어떤 도구를 부를지 판단
- tools: LangGraph 프리빌트 ToolNode — 도구 실행, user_id는 InjectedState로 주입
- 수집 결과는 대화에 쌓인 ToolMessage에서 추출한다 (별도 사이드 채널 불필요)
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Annotated

from typing_extensions import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import InjectedState, ToolNode, tools_condition

from app.agents.skills import gps_skill, pghd_skill, rag_skill, weather_skill, park_skill
from app.config import settings
from app.llm import chat_llm
from app.trace.tracer import trace_event

_SENTINEL = "결과 없음"

log = logging.getLogger("react")


class _ReactState(TypedDict):
    messages: Annotated[list, add_messages]
    user_id: str


# ── 도구 정의 (user_id는 모델이 채우지 않고 state에서 주입) ───────────────────

@tool
def get_pghd(user_id: Annotated[str, InjectedState("user_id")]) -> str:
    """사용자의 최근 7일 걸음수·활동시간·수면·심박 데이터를 조회한다."""
    r = pghd_skill.run(user_id=user_id)
    return r.to_context_block() or _SENTINEL


@tool
def get_gps(user_id: Annotated[str, InjectedState("user_id")]) -> str:
    """사용자의 최근 운동 위치·경로를 조회한다 (야외 운동 장소 추천 등)."""
    r = gps_skill.run(user_id=user_id)
    return r.to_context_block() or _SENTINEL


@tool
def search_guideline(query: str, user_id: Annotated[str, InjectedState("user_id")]) -> str:
    """운동 방법·자세·권장 기준 등 신체활동 가이드라인 문서를 검색한다."""
    r = rag_skill.run(user_id=user_id, query=query)
    return r.to_context_block() or _SENTINEL


@tool
def get_weather(user_id: Annotated[str, InjectedState("user_id")]) -> str:
    """현재 위치의 오늘 날씨(강수·기온·하늘)를 조회해 야외/실내 운동 적합도를 판단한다."""
    r = weather_skill.run(user_id=user_id)
    return r.to_context_block() or _SENTINEL


@tool
def find_parks(user_id: Annotated[str, InjectedState("user_id")], wide: bool = False) -> str:
    """현재 위치 기준 근처에서 운동할 수 있는 공원을 거리(m)와 함께 찾는다 (묘지·어린이공원 등 제외).
    사용자가 '넓은 곳/큰 공원'을 원하면 wide=True로 호출 — 면적 큰 공원을 우선해 더 넓은 반경에서 찾는다."""
    r = park_skill.run(user_id=user_id, prefer_large=wide)
    return r.to_context_block() or _SENTINEL


_ALL_TOOLS = {"pghd": get_pghd, "gps": get_gps, "rag": search_guideline,
              "weather": get_weather, "park": find_parks}

_REACT_SYSTEM = (
    "질문 또는 계획 수립에 필요한 정보를 도구로 수집합니다.\n"
    "- 데이터가 필요하면 도구를 호출하세요. 받은 결과를 보고 더 필요하면 또 호출하세요.\n"
    "- 정보가 충분하면 도구 호출을 멈추고 한 줄로 마무리합니다.\n"
    "- 불필요한 잡담·감정 표현·단순 인사에는 아무 도구도 호출하지 마세요."
)


def _make_llm(tools):
    return chat_llm(model=settings.ollama_question_model, temperature=0.1, tools=tools)


@lru_cache(maxsize=8)
def _build_graph(tool_names: tuple[str, ...]):
    """도구 조합별로 컴파일된 그래프를 캐싱 (도구셋이 바뀔 때만 재컴파일)."""
    tools = [_ALL_TOOLS[n] for n in tool_names]
    bound = _make_llm(tools)

    def model_node(state: _ReactState) -> dict:
        return {"messages": [bound.invoke(state["messages"])]}

    builder = StateGraph(_ReactState)
    builder.add_node("model", model_node)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "model")
    builder.add_conditional_edges("model", tools_condition)  # tool_calls 있으면 tools, 없으면 END
    builder.add_edge("tools", "model")
    return builder.compile()


def gather_react_context(
    user_id: str,
    messages: list[dict],
    tool_names: tuple[str, ...] = ("pghd", "gps", "rag", "weather", "park"),
    max_tool_rounds: int = 3,
) -> str:
    """ReAct 반복 루프로 컨텍스트를 수집해 관찰 블록 문자열을 반환한다 (없으면 빈 문자열).

    tool_names: 이 호출에서 허용할 도구 (coach는 pghd 제외 — 실시간 sync 대기 회피).
    max_tool_rounds: 도구 호출 라운드 상한 (무한 루프 방지).
    """
    graph = _build_graph(tuple(tool_names))

    conv: list = [SystemMessage(content=_REACT_SYSTEM)]
    for m in messages:
        if m["role"] == "user":
            conv.append(HumanMessage(content=m["content"]))
        else:
            conv.append(AIMessage(content=m["content"]))

    # 각 라운드 = model + tools(2 step) + 마지막 정리 model. 한도 초과 시 GraphRecursionError.
    limit = max_tool_rounds * 2 + 2

    log.info("[%s] ReAct 시작 — 허용 툴=%s, 마지막 발화=%r",
             user_id, list(tool_names), messages[-1]["content"] if messages else "")

    observations: list[str] = []
    called: list[str] = []
    try:
        # updates 스트림: 단계별 메시지를 받아, 한도 초과로 중단되어도 이미 모인 관찰은 보존
        for chunk in graph.stream(
            {"messages": conv, "user_id": user_id},
            {"recursion_limit": limit},
            stream_mode="updates",
        ):
            for update in chunk.values():
                for msg in (update or {}).get("messages", []):
                    if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                        for tc in msg.tool_calls:
                            called.append(tc["name"])
                            log.info("[%s] 툴 호출: %s(%s)", user_id, tc["name"],
                                     tc.get("args", {}))
                            trace_event("tool_call", node="react", tool=tc["name"],
                                        args=tc.get("args", {}))
                    if isinstance(msg, ToolMessage):
                        content = (msg.content or "").strip()
                        preview = content.replace("\n", " ")[:120]
                        log.info("[%s] 툴 결과[%s]: %s", user_id, msg.name, preview)
                        trace_event("tool_result", node="react", tool=msg.name, preview=preview)
                        if content and content != _SENTINEL and content not in observations:
                            observations.append(content)
    except Exception as e:
        log.warning("[%s] ReAct 루프 예외(부분 관찰 유지): %s", user_id, e)

    log.info("[%s] ReAct 종료 — 호출 툴=%s, 관찰 %d건",
             user_id, called or "없음", len(observations))
    return "\n\n".join(observations)
