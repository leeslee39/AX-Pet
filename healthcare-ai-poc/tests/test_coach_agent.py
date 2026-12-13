from unittest.mock import patch, MagicMock
from app.graph.state import AgentState
from app.agents.coach_agent import coach_agent_node


def _make_state(persona: str | None = "활동 수준: 낮음", feedback: str | None = None) -> AgentState:
    return {
        "user_id": "test_user",
        "session_date": "2026-05-07",
        "session_type": "daily_coaching",
        "messages": [],
        "persona_summary": persona,
        "coaching_plan": None,
        "counsel_feedback": feedback,
        "persona_updated": False,
        "next_node": None,
    }


def _mock_llm(plan_text: str):
    mock = MagicMock()
    mock.chat.return_value = MagicMock(message=MagicMock(content=plan_text))
    return mock


@patch("app.agents.coach_agent._save_plan")
@patch("app.agents.coach_agent._get_recent_feedback", return_value="피드백 없음")
@patch("app.agents.coach_agent._get_recent_pghd", return_value="걸음수=3000")
@patch("app.agents.coach_agent.Ollama")
def test_coach_generates_plan(mock_cls, _pghd, _fb, mock_save):
    plan = "오늘의 플랜:\n- 운동 1: 스트레칭 5분"
    mock_cls.return_value = _mock_llm(plan)

    result = coach_agent_node(_make_state())

    assert result["coaching_plan"] == plan
    assert result["messages"][0]["role"] == "assistant"
    mock_save.assert_called_once()


@patch("app.agents.coach_agent._save_plan")
@patch("app.agents.coach_agent._get_recent_feedback", return_value="피드백 없음")
@patch("app.agents.coach_agent._get_recent_pghd", return_value="")
@patch("app.agents.coach_agent.load_persona", return_value=None)
@patch("app.agents.coach_agent.Ollama")
def test_coach_handles_missing_persona(mock_cls, _lp, _pghd, _fb, _save):
    """페르소나 없을 때도 플랜 생성이 실패하지 않아야 한다."""
    mock_cls.return_value = _mock_llm("가벼운 스트레칭을 추천드려요.")
    result = coach_agent_node(_make_state(persona=None))
    assert result["coaching_plan"] is not None


@patch("app.agents.coach_agent._save_plan")
@patch("app.agents.coach_agent._get_recent_feedback", return_value="강도_조정: 하향")
@patch("app.agents.coach_agent._get_recent_pghd", return_value="걸음수=1500")
@patch("app.agents.coach_agent.Ollama")
def test_coach_uses_counsel_feedback(mock_cls, _pghd, _fb, _save):
    """상담 피드백이 LLM 호출 시 컨텍스트에 포함되는지 확인."""
    mock_cls.return_value = _mock_llm("오늘은 쉬어가는 날로 설정했어요.")
    result = coach_agent_node(_make_state(feedback="강도_조정: 하향"))

    # LLM에 전달된 메시지에 피드백이 포함됐는지 검증
    call_args = mock_cls.return_value.chat.call_args[0][0]
    context_text = " ".join(m.content for m in call_args)
    assert "강도_조정: 하향" in context_text
