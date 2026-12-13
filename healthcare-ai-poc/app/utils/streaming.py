import contextvars
from typing import Callable

# 요청마다 고유한 이벤트 writer 함수 보관.
# asyncio context → run_in_executor thread 로 자동 전파된다.
_event_writer: contextvars.ContextVar[
    Callable[[dict | None], None] | None
] = contextvars.ContextVar("event_writer", default=None)


def write_token(token: str) -> None:
    """agent 노드에서 호출 — 토큰 스트리밍."""
    writer = _event_writer.get()
    if writer:
        writer({"type": "token", "content": token})


def write_event(event: dict) -> None:
    """token 외 구조화된 이벤트 전송 (예: choices)."""
    writer = _event_writer.get()
    if writer:
        writer(event)


def write_status(label: str) -> None:
    """에이전트의 현재 작업 상태를 앱에 표시 (예: '정보를 살펴보는 중')."""
    writer = _event_writer.get()
    if writer:
        writer({"type": "status", "label": label})


def close_stream() -> None:
    """그래프 실행 완료 후 sentinel(None) 전송."""
    writer = _event_writer.get()
    if writer:
        writer(None)
