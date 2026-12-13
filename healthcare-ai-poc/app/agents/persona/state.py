from typing import Annotated, TypedDict
from operator import add

REQUIRED_FIELDS = [
    "motivation_trigger",  # 운동 동기가 생기는 순간/이유
    "consistency_type",    # 꾸준형 vs 작심삼일
    "social_preference",   # 혼자 vs 그룹
    "stress_coping",       # 스트레스·피로 해소 방식
    "self_barrier",        # 스스로 생각하는 운동 안 하는 이유
    "goal_style",          # 계획형 vs 즉흥형
    "health_condition",    # 운동 안전에 영향을 주는 건강 상태·기저질환
]

# 기본 7개 질문 — LLM 없이 즉시 반환
# 성격 파악은 경험·상황·비유로 간접 유도하되, 건강 상태는 안전 영역이라 마지막에 직접 확인한다.
BASE_QUESTIONS: dict[str, str] = {
    "motivation_trigger": "최근에 '운동해야 하는데...' 싶었던 순간이 있었나요? 어떨 때였어요?",
    "consistency_type":   "혹시 운동 시작해보려다 흐지부지된 경험이 있으세요? 어떤 상황이었나요?",
    "social_preference":  "주변에 같이 운동할 사람이 있으면 더 잘 될 것 같으세요, 혼자 하는 게 편할 것 같으세요?",
    "stress_coping":      "많이 피곤하거나 스트레스 받은 날엔 집에 오면 보통 뭐 하고 싶으세요?",
    "self_barrier":       "운동 시작하려다 결국 안 하게 되는 날, 주로 어떤 생각이 드세요?",
    "goal_style":         "여행 갈 때 일정 다 짜놓는 편이에요, 아니면 현지에서 즉흥적으로 돌아다니는 편이에요?",
    "health_condition":   "마지막으로, 안전한 운동을 위해 여쭤볼게요. 고혈압·당뇨·관절/허리 문제나 심장 질환처럼 운동할 때 주의해야 할 건강 상태나 진단받으신 게 있으세요? (없으면 '없어요'라고 답해주셔도 돼요)",
}

MAX_FOLLOWUP = 6
FOLLOWUP_DONE_MARKER = "충분합니다"


class PersonaAgentState(TypedDict):
    user_id: str
    messages: Annotated[list, add]   # 대화 누적
    collected_info: dict             # {field: value}
    missing_fields: list[str]        # 기본 7개 중 미수집 필드
    followup_count: int              # 추가 질문 횟수 (최대 6)
    followup_complete: bool          # LLM이 "충분합니다" 판단
    persona_text: str | None
    persona_saved: bool
