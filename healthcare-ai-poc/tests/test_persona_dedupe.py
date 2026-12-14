"""온보딩 추가 질문 중복 막기 — 실제 서버 로그에서 나온 중복 사례로 검사한다 (LLM 불필요)."""
from types import SimpleNamespace

import pytest

from app.agents.persona import nodes
from app.agents.persona.state import BASE_QUESTIONS, REQUIRED_FIELDS
from app.utils import prefetch

PREV_Q = "만약 누군가 '내일부터 당장 빡세게 운동하자!'라고 제안한다면, 어떤 운동이었을 때 '오, 그건 좀 해볼 만하다' 싶을 것 같아요?"


def _conversation(extra: list[dict] | None = None) -> list[dict]:
    msgs = []
    for f in REQUIRED_FIELDS:
        msgs += [{"role": "assistant", "content": BASE_QUESTIONS[f]}, {"role": "user", "content": "음 글쎄요"}]
    msgs += [{"role": "assistant", "content": PREV_Q}, {"role": "user", "content": "러닝이요"}]
    return msgs + (extra or [])


def _state(messages):
    return {"user_id": "dedupe-user", "messages": messages, "collected_info": {}, "missing_fields": [],
            "followup_count": 1, "followup_complete": False, "persona_text": None, "persona_saved": False}


class FakeLLM:
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []

    def stream_chat(self, msgs):
        self.prompts.append(msgs[-1].content)
        text = self.answers.pop(0)
        return [SimpleNamespace(delta=text)]


@pytest.fixture
def llm(monkeypatch):
    holder = {}

    def use(answers):
        holder["llm"] = FakeLLM(answers)
        monkeypatch.setattr(nodes, "_get_llm", lambda *a, **k: holder["llm"])
        return holder["llm"]

    prefetch.pop_prefetched("dedupe-user")
    return use


@pytest.mark.parametrize("a,b,dup", [
    ("운동하러 나가야 한다면, 어느 정도 거리까지는 부담 없이 나갈 수 있을 것 같아요?",
     "운동하러 나간다면, 어느 정도 거리까지는 부담 없이 나갈 수 있을 것 같아요?", True),
    ("오늘 하루를 돌아보면, 가장 아무것도 안 해도 되는 자유로운 시간이 언제예요?",
     "그럼 혹시, 요즘 일과를 돌아봤을 때 하루 중 가장 아무것도 안 해도 되는 여유로운 시간이 언제예요?", True),
    ("친구가 '같이 운동하자'고 한다면, 어떤 종목이면 '오 그거 괜찮겠다' 싶을 것 같아요?",
     BASE_QUESTIONS["social_preference"], False),
    (BASE_QUESTIONS["stress_coping"], BASE_QUESTIONS["self_barrier"], False),
])
def test_similarity_separates_real_cases(a, b, dup):
    assert (nodes.question_similarity(a, b) >= nodes.DUP_THRESHOLD) is dup


def test_stale_prefetched_duplicate_is_dropped_and_a_new_question_is_made(llm):
    # 로그에서 본 버그: 답을 받기 전에 미리 만든 질문이 방금 한 질문과 똑같다
    prefetch.put_prefetched("dedupe-user", PREV_Q)
    fake = llm(["반년 뒤에 어떤 모습이면 '아 진짜 잘했다' 싶을 것 같아요?"])
    out = nodes.followup_node(_state(_conversation()))
    assert out["messages"][0]["content"].startswith("반년 뒤에")
    assert "[이미 한 질문" in fake.prompts[0] and PREV_Q in fake.prompts[0]


def test_good_prefetched_question_is_used_without_llm(llm):
    prefetch.put_prefetched("dedupe-user", "살면서 운동 말고 뭔가를 꾸준히 해본 경험이 있어요?")
    fake = llm([])
    out = nodes.followup_node(_state(_conversation()))
    assert out["messages"][0]["content"].startswith("살면서") and fake.prompts == []


def test_llm_duplicate_is_regenerated_with_feedback(llm):
    fake = llm([PREV_Q, "반년 뒤에 어떤 모습이면 좋을 것 같아요?"])
    out = nodes.followup_node(_state(_conversation()))
    assert out["messages"][0]["content"].startswith("반년 뒤에")
    assert "[방금 만든 질문" in fake.prompts[1]


def test_keeps_repeating_then_interview_ends_instead_of_asking_again(llm):
    llm([PREV_Q, PREV_Q, PREV_Q])
    out = nodes.followup_node(_state(_conversation()))
    assert out == {"followup_complete": True}


def test_prefetch_prompt_knows_last_question_is_unanswered(llm):
    msgs = _conversation()[:-1]   # 마지막 질문에 아직 답이 없다
    fake = llm(["반년 뒤에 어떤 모습이면 좋을 것 같아요?"])
    nodes.followup_node(_state(msgs))
    assert "[아직 답을 기다리는 질문]" in fake.prompts[0]


def test_new_interview_discards_old_prefetch():
    prefetch.put_prefetched("dedupe-user", "지난번 질문")
    nodes.base_interview_node(_state([]))
    assert prefetch.pop_prefetched("dedupe-user") is None
