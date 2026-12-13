import asyncio
import json
import uuid
from datetime import date
from typing import Callable

from fastapi import APIRouter, Header

from app.api.deps import check_user
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.graph.graph import graph
from app.graph.state import AgentState, Message
from app.utils.streaming import _event_writer
from app.trace.tracer import start_run, end_run

router = APIRouter()


class ChatRequest(BaseModel):
    user_id: str
    session_type: str
    message: str
    history: list[Message] = []
    session_id: str | None = None   # 상담 세션 식별자 (앱이 모달 열 때 1회 생성)


def _build_state(body: ChatRequest) -> AgentState:
    return {
        "user_id": body.user_id,
        "session_date": date.today().isoformat(),
        "session_type": body.session_type,
        "messages": body.history + [{"role": "user", "content": body.message}],
        "persona_summary": None,
        "coaching_plan": None,
        "counsel_feedback": None,
        "persona_updated": False,
        "next_node": None,
        "counsel_turn": 0,
    }


def _thread_id(body: ChatRequest) -> str:
    """체크포인터 스레드 키.

    - 상담(counseling): 앱이 모달을 열 때 생성한 session_id 단위로 thread를 묶는다.
      → 세션별 격리(일반 채팅 vs 구조화 "시작"이 섞이지 않음) + 세션 내 영속성
        (refresh·재전송에도 phase 안전). session_id가 없으면(구버전 앱) 요청당 fresh
        thread로 폴백한다.
    - 코칭/온보딩: 영속 thread 유지.
    """
    if body.session_type == "onboarding":
        return f"onboarding:{body.user_id}"
    if body.session_type == "counseling":
        sid = body.session_id or uuid.uuid4()
        return f"counsel:{body.user_id}:{sid}"
    return f"coach:{body.user_id}:{date.today().isoformat()}"


def _make_input(body: ChatRequest, config: dict) -> AgentState | dict:
    """기존 스레드면 새 사용자 메시지만 보내 누적(add reducer) — 클라이언트가 보낸
    history와의 중복을 막는다. 신규 스레드면 전체 상태로 시드한다.
    제어 필드(next_node·persona_updated)는 매 턴 리셋해 이전 핸드오프 잔재로
    잘못 라우팅되는 것을 방지한다."""
    existing = graph.get_state(config)
    if existing.values:
        return {
            "messages": [{"role": "user", "content": body.message}],
            "next_node": None,
            "persona_updated": False,
        }
    return _build_state(body)


def _run_graph(graph_input: dict, config: dict, writer_fn: Callable, meta: dict) -> dict:
    """동기 함수 — 스레드 풀에서 실행.
    writer_fn·트레이스 run을 스레드 내부에서 직접 set해 contextvars 전파 문제를 우회한다."""
    _event_writer.set(writer_fn)
    start_run(config["configurable"]["thread_id"],
              user_id=meta.get("user_id"), session_type=meta.get("session_type"), kind="chat")
    try:
        result = graph.invoke(graph_input, config)
        end_run("ok")
        return result
    except Exception:
        end_run("error")
        raise
    finally:
        writer_fn(None)  # sentinel — 스트림 종료


@router.post("/")
async def chat(body: ChatRequest, authorization: str | None = Header(None), x_admin_key: str | None = Header(None)):
    check_user(body.user_id, authorization, x_admin_key, "POST /api/chat/")
    loop = asyncio.get_event_loop()
    event_queue: asyncio.Queue[dict | None] = asyncio.Queue()

    def writer_fn(e):
        asyncio.run_coroutine_threadsafe(event_queue.put(e), loop)

    config = {"configurable": {"thread_id": _thread_id(body)}}
    graph_input = _make_input(body, config)

    meta = {"user_id": body.user_id, "session_type": body.session_type}

    async def generate():
        future = loop.run_in_executor(None, _run_graph, graph_input, config, writer_fn, meta)

        while True:
            event = await event_queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        result = await future
        assistant_msgs = [m for m in result["messages"] if m["role"] == "assistant"]
        last_response = assistant_msgs[-1]["content"] if assistant_msgs else ""

        final = {
            "type": "done",
            "response": last_response,
            "history": result["messages"],
            "persona_updated": result.get("persona_updated", False),
        }
        yield f"data: {json.dumps(final, ensure_ascii=False)}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
