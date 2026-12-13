"""구조화 트레이싱 — thread_id·run_id 상관키로 멀티에이전트 실행을 감사 가능하게 잇는다.

흩어진 사람용 파일 로그(coach_agent.log 등)를 *기계가 읽는* 단일 트레이스 스트림으로
승격한다. 각 이벤트는 logs/trace.jsonl 에 한 줄 JSON으로 append 된다.

상관 모델:
- run: 한 번의 그래프 실행(채팅 1턴 / 배치 1유저 / eval 1회). run_id로 식별.
- thread_id: LangGraph 체크포인터 스레드(대화/세션) — 여러 run을 한 사용자 맥락으로 묶음.
- 노드 span(latency) · 도구호출 · LLM호출(토큰) · 폴백 경로 · 에스컬레이션 · eval 결과를
  모두 같은 (thread_id, run_id) 아래로 연결한다.

트레이싱은 절대 본 기능을 깨면 안 된다 — 모든 쓰기는 예외를 삼킨다(best-effort).
contextvars를 쓰므로 'run 시작'은 그래프가 실제로 도는 스레드 안에서 호출해야 한다
(streaming._event_writer와 동일한 제약 — run_in_executor 스레드 내부에서 set)."""
from __future__ import annotations

import contextvars
import json
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from app.utils.timeutil import now_kst

_LOG_DIR = Path(__file__).parent.parent.parent / "logs"
_LOG_DIR.mkdir(exist_ok=True)
_TRACE_PATH = _LOG_DIR / "trace.jsonl"

_lock = threading.Lock()

# 현재 run 컨텍스트 {run_id, thread_id, user_id, session_type, kind}
_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("trace_run", default=None)


def _write(kind: str, fields: dict) -> None:
    """트레이스 한 줄을 JSONL로 append. 실패해도 조용히 넘어간다(best-effort)."""
    try:
        ctx = _current.get() or {}
        record = {
            "ts": now_kst().isoformat(),
            "run_id": ctx.get("run_id"),
            "thread_id": ctx.get("thread_id"),
            "user_id": ctx.get("user_id"),
            "session_type": ctx.get("session_type"),
            "run_kind": ctx.get("kind"),
            **fields,
            "kind": kind,   # 이벤트 종류 — fields가 덮어쓰지 못하도록 마지막에 고정
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _lock:
            with _TRACE_PATH.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def start_run(thread_id: str | None, user_id: str | None = None,
              session_type: str | None = None, kind: str = "chat") -> str:
    """새 run을 시작하고 run_id를 반환. 그래프 실행 스레드 안에서 호출할 것."""
    run_id = uuid.uuid4().hex[:12]
    try:
        _current.set({
            "run_id": run_id,
            "thread_id": thread_id,
            "user_id": user_id,
            "session_type": session_type,
            "kind": kind,
        })
    except Exception:
        pass
    _write("run_start", {})
    return run_id


def end_run(status: str = "ok", **extra) -> None:
    _write("run_end", {"status": status, **extra})
    try:
        _current.set(None)
    except Exception:
        pass


def trace_event(kind: str, **fields) -> None:
    """임의의 트레이스 이벤트를 현재 run 아래에 기록한다.

    주요 kind: tool_call, tool_result, llm_call, fallback, escalation,
              autonomy_intervene, eval_result."""
    _write(kind, fields)


@contextmanager
def span(node: str, **fields):
    """노드/구간 실행 시간을 latency_ms로 기록하는 컨텍스트 매니저."""
    t0 = time.monotonic()
    _write("node_enter", {"node": node, **fields})
    status = "ok"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        _write("node_exit", {
            "node": node,
            "status": status,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        })


def traced_node(name: str, fn):
    """LangGraph 노드 함수를 span으로 감싸 진입/종료·지연을 트레이스한다."""
    def wrapper(state):
        with span(name):
            return fn(state)
    wrapper.__name__ = getattr(fn, "__name__", name)
    return wrapper
