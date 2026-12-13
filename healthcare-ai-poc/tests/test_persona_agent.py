from unittest.mock import patch, MagicMock
from app.graph.state import AgentState
from app.agents.persona_agent import persona_agent_node


def _make_state(messages: list[dict]) -> AgentState:
    return {
        "user_id": "test_user",
        "session_date": "2026-05-07",
        "session_type": "onboarding",
        "messages": messages,
        "persona_summary": None,
        "coaching_plan": None,
        "counsel_feedback": None,
        "persona_updated": False,
        "next_node": None,
    }


def _mock_llm(response_text: str):
    mock = MagicMock()
    mock.chat.return_value = MagicMock(message=MagicMock(content=response_text))
    return mock


@patch("app.agents.persona_agent.Ollama")
def test_persona_agent_asks_question(mock_cls):
    """답변이 적을 때 LLM이 다음 질문을 반환한다."""
    mock_cls.return_value = _mock_llm("평소 운동을 얼마나 자주 하시나요?")

    state = _make_state([{"role": "user", "content": "안녕하세요."}])
    result = persona_agent_node(state)

    assert result["messages"][0]["role"] == "assistant"
    assert "persona_summary" not in result or result.get("persona_summary") is None


@patch("app.agents.persona_agent.save_persona")
@patch("app.agents.persona_agent.Ollama")
def test_persona_agent_finalizes_after_5_turns(mock_cls, mock_save):
    """사용자 답변 5개 이상 + 페르소나 마커 → 저장 후 persona_summary 반환."""
    persona_text = (
        "활동 수준: 낮음\n선호 운동: 걷기\n가능 시간대: 저녁\n"
        "주요 장애 요인: 피로\n동기 유형: 건강\n코칭 스타일 권장: 격려형"
    )
    mock_cls.return_value = _mock_llm(persona_text)

    messages = []
    for i in range(5):
        messages.append({"role": "user", "content": f"답변 {i+1}"})
        if i < 4:
            messages.append({"role": "assistant", "content": f"질문 {i+2}"})

    state = _make_state(messages)
    result = persona_agent_node(state)

    assert result["persona_summary"] == persona_text
    mock_save.assert_called_once_with("test_user", persona_text)


@patch("app.agents.persona_agent.Ollama")
def test_persona_agent_no_save_below_5_turns(mock_cls):
    """사용자 답변 4개 이하면 페르소나 마커가 있어도 저장하지 않는다."""
    persona_text = "활동 수준: 중간\n선호 운동: 달리기"
    mock_cls.return_value = _mock_llm(persona_text)

    messages = [{"role": "user", "content": f"답변 {i}"} for i in range(4)]
    state = _make_state(messages)
    result = persona_agent_node(state)

    assert result.get("persona_summary") is None
