import logging
import threading
from app.graph.state import AgentState
from app.agents.persona.graph import build_persona_subgraph
from app.agents.persona.state import PersonaAgentState, REQUIRED_FIELDS, MAX_FOLLOWUP, FOLLOWUP_DONE_MARKER
from app.utils.prefetch import put_prefetched, _store, _lock

log = logging.getLogger(__name__)
_subgraph = build_persona_subgraph()

# 기본 질문 몇 번째 답변 시점부터 prefetch 시작할지 (뒤에서 N번째)
_PREFETCH_EARLY_FROM = 1  # 마지막 1개 기본 질문 남았을 때부터


def _estimate_followup_count(messages: list) -> int:
    n_user = sum(1 for m in messages if m["role"] == "user")
    return max(0, n_user - len(REQUIRED_FIELDS))


def _run_prefetch(user_id: str, messages: list) -> None:
    """백그라운드 스레드: extract → followup_node 직접 호출로 다음 질문 미리 생성.
    그래프 라우터를 우회하므로 기본 질문 단계에서도 동작한다."""
    from app.agents.persona.nodes import extract_node, followup_node

    try:
        print(f"[prefetch] 시작 user={user_id} msgs={len(messages)}", flush=True)
        state: PersonaAgentState = {
            "user_id": user_id,
            "messages": messages,
            "collected_info": {},
            "missing_fields": REQUIRED_FIELDS.copy(),
            "followup_count": _estimate_followup_count(messages),
            "followup_complete": False,
            "persona_text": None,
            "persona_saved": False,
        }

        extract_result = extract_node(state)
        state = {**state, **extract_result}

        if state.get("followup_complete") or state.get("followup_count", 0) >= MAX_FOLLOWUP:
            print(f"[prefetch] followup 불필요 user={user_id}", flush=True)
            return

        followup_result = followup_node(state)
        new_msgs = followup_result.get("messages", [])
        content = new_msgs[-1]["content"] if new_msgs else ""
        print(f"[prefetch] followup 결과 user={user_id} len={len(content)} content={content[:60]!r}", flush=True)
        if content and FOLLOWUP_DONE_MARKER not in content:
            put_prefetched(user_id, content)
            print(f"[prefetch] 저장 완료 user={user_id}", flush=True)
        else:
            print(f"[prefetch] 저장 없음 (빈 응답 or 충분합니다) user={user_id}", flush=True)
    except Exception as e:
        print(f"[prefetch] 실패 user={user_id}: {e}", flush=True)


def _should_prefetch(user_id: str) -> bool:
    with _lock:
        return user_id not in _store


def persona_agent_node(state: AgentState) -> dict:
    """온보딩 서브그래프 실행: extract → base_interview | followup | synthesize → save."""
    initial_len = len(state["messages"])

    result = _subgraph.invoke({
        "user_id": state["user_id"],
        "messages": state["messages"],
        "collected_info": {},
        "missing_fields": REQUIRED_FIELDS.copy(),
        "followup_count": _estimate_followup_count(state["messages"]),
        "followup_complete": False,
        "persona_text": None,
        "persona_saved": False,
    })

    new_messages = result["messages"][initial_len:]
    out: dict = {"messages": new_messages}

    if result.get("persona_text"):
        out["persona_summary"] = result["persona_text"]
    if result.get("persona_saved"):
        out["persona_updated"] = True

    n_assistant = sum(1 for m in result["messages"] if m["role"] == "assistant")
    followup_count = result.get("followup_count", 0)

    # 기본 질문 마지막 2개 구간: followup Q1 조기 prefetch
    in_base_phase = n_assistant <= len(REQUIRED_FIELDS)
    early_prefetch = in_base_phase and n_assistant >= len(REQUIRED_FIELDS) - _PREFETCH_EARLY_FROM

    # followup 단계: 다음 질문 prefetch
    in_followup_phase = (
        not result.get("persona_saved")
        and followup_count > 0
        and followup_count < MAX_FOLLOWUP
        and not result.get("followup_complete")
    )

    if (early_prefetch or in_followup_phase) and _should_prefetch(state["user_id"]):
        threading.Thread(
            target=_run_prefetch,
            args=(state["user_id"], result["messages"]),
            daemon=True,
        ).start()

    return out
