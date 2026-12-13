from typing import Annotated, TypedDict
from operator import add


class Message(TypedDict):
    role: str     # "user" | "assistant"
    content: str


class AgentState(TypedDict):
    user_id: str
    session_date: str          # ISO 형식 (YYYY-MM-DD)
    session_type: str          # "onboarding" | "daily_coaching" | "counseling"
    messages: Annotated[list[Message], add]   # 누적 append
    persona_summary: str | None
    coaching_plan: str | None
    counsel_feedback: str | None
    persona_updated: bool
    next_node: str | None
    counsel_turn: int          # 구조화 상담 진행 턴 수 (체크포인터로 영속) — len(messages) 대체
    exploration_resolved: bool # 이번 세션에서 자율 탐색 목표를 해소했는지 (세션당 최대 1개)
