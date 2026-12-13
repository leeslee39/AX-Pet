"""
양방향 루프 통합 테스트.
Ollama / ChromaDB 없이도 실행되도록 LLM·DB 호출을 모두 mock 처리한다.
"""
from unittest.mock import patch, MagicMock
from app.graph.graph import graph
from app.graph.state import AgentState

_PERSONA_TEXT = (
    "활동 수준: 낮음\n선호 운동: 걷기\n가능 시간대: 저녁\n"
    "주요 장애 요인: 피로\n동기 유형: 건강\n코칭 스타일 권장: 격려형"
)
_PLAN_TEXT = "오늘의 플랜:\n- 목표: 몸 깨우기\n- 운동 1: 스트레칭 5분"
_COUNSEL_TEXT = (
    "오늘 수고하셨어요! 내일도 함께해요.\n\n"
    "페르소나_변경: 없음\n강도_조정: 유지\n특이사항: 동일 강도 유지"
)


def _make_state(session_type: str, **kwargs) -> AgentState:
    base: AgentState = {
        "user_id": "loop_user",
        "session_date": "2026-05-07",
        "session_type": session_type,
        "messages": [],
        "persona_summary": None,
        "coaching_plan": None,
        "counsel_feedback": None,
        "persona_updated": False,
        "next_node": None,
    }
    return {**base, **kwargs}


def _llm_mock(text: str) -> MagicMock:
    m = MagicMock()
    m.chat.return_value = MagicMock(message=MagicMock(content=text))
    return m


# ── 개별 노드 테스트 ──────────────────────────────────────────────────────────

@patch("app.agents.persona_agent.save_persona")
@patch("app.agents.persona_agent.Ollama")
def test_onboarding_node(mock_cls, mock_save):
    mock_cls.return_value = _llm_mock(_PERSONA_TEXT)
    messages = [{"role": "user", "content": f"답변 {i}"} for i in range(5)]
    result = graph.invoke(_make_state("onboarding", messages=messages))

    assert result["persona_summary"] == _PERSONA_TEXT
    mock_save.assert_called_once()


@patch("app.agents.coach_agent._save_plan")
@patch("app.agents.coach_agent._get_recent_feedback", return_value="피드백 없음")
@patch("app.agents.coach_agent._get_recent_pghd", return_value="걸음수=3000")
@patch("app.agents.coach_agent.Ollama")
def test_coaching_node(mock_cls, _pghd, _fb, _save):
    mock_cls.return_value = _llm_mock(_PLAN_TEXT)
    result = graph.invoke(_make_state("daily_coaching", persona_summary=_PERSONA_TEXT))

    assert result["coaching_plan"] == _PLAN_TEXT
    _save.assert_called_once()


@patch("app.agents.counsel_agent._save_counseling")
@patch("app.agents.counsel_agent.save_persona")
@patch("app.agents.counsel_agent.load_persona", return_value=_PERSONA_TEXT)
@patch("app.agents.counsel_agent._get_today_plan", return_value=_PLAN_TEXT)
@patch("app.agents.counsel_agent.Ollama")
def test_counseling_node(mock_cls, _plan, _load, _save_p, _save_c):
    mock_cls.return_value = _llm_mock(_COUNSEL_TEXT)
    result = graph.invoke(_make_state(
        "counseling",
        messages=[{"role": "user", "content": "오늘 스트레칭 했어요 ★★★"}],
    ))

    assert result["counsel_feedback"] is not None
    assert "페르소나_변경" in result["counsel_feedback"]
    _save_c.assert_called_once()


# ── 전체 루프 통합 테스트 ─────────────────────────────────────────────────────

@patch("app.agents.counsel_agent._save_counseling")
@patch("app.agents.counsel_agent.save_persona")
@patch("app.agents.counsel_agent.load_persona", return_value=_PERSONA_TEXT)
@patch("app.agents.counsel_agent._get_today_plan", return_value=_PLAN_TEXT)
@patch("app.agents.counsel_agent.Ollama")
@patch("app.agents.coach_agent._save_plan")
@patch("app.agents.coach_agent._get_recent_feedback", return_value="피드백 없음")
@patch("app.agents.coach_agent._get_recent_pghd", return_value="걸음수=3000")
@patch("app.agents.coach_agent.Ollama")
@patch("app.agents.persona_agent.save_persona")
@patch("app.agents.persona_agent.Ollama")
def test_full_loop(
    p_cls, p_save,
    c_cls, _pghd, _fb, _c_save,
    cs_cls, _cs_plan, _cs_load, _cs_sp, _cs_sc,
):
    """온보딩 → 코칭 → 상담 전체 루프를 모킹하여 데이터 흐름을 검증한다."""
    p_cls.return_value = _llm_mock(_PERSONA_TEXT)
    c_cls.return_value = _llm_mock(_PLAN_TEXT)
    cs_cls.return_value = _llm_mock(_COUNSEL_TEXT)

    # Step 1: 온보딩
    r1 = graph.invoke(_make_state(
        "onboarding",
        messages=[{"role": "user", "content": f"답변 {i}"} for i in range(5)],
    ))
    assert r1["persona_summary"] == _PERSONA_TEXT

    # Step 2: 코칭 (온보딩에서 생성된 페르소나 사용)
    r2 = graph.invoke(_make_state("daily_coaching", persona_summary=r1["persona_summary"]))
    assert r2["coaching_plan"] == _PLAN_TEXT

    # Step 3: 상담 (코칭 플랜 + 사용자 응답)
    r3 = graph.invoke(_make_state(
        "counseling",
        coaching_plan=r2["coaching_plan"],
        messages=[{"role": "user", "content": "스트레칭 완료 ★★★★"}],
    ))
    assert r3["counsel_feedback"] is not None
    _cs_sc.assert_called_once()
