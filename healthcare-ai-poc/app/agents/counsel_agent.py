import json
import logging
import re
from datetime import date, timedelta
from dateutil.relativedelta import relativedelta
from pathlib import Path
from llama_index.core.llms import ChatMessage, MessageRole
from app.llm import index_llm
from app.graph.state import AgentState
from app.rag.persona_store import (
    load_persona, save_persona, compress_persona_if_needed,
    extract_section, split_body, rebuild_persona, EXPLORATION_HEADER, HISTORY_HEADER,
)
from app.db.sql_store import get_session, CounselingHistory, CoachingHistory, DailyStats, LongTermGoal, GoalProgress
from app.config import settings
from app.utils.streaming import write_token, write_event, write_status, _event_writer
from app.agents.tools import (
    GENERAL_TOOLS, FINALE_TOOLS, extract_tool_calls, apply_tool_calls, GoalData,
    filter_new_facts,
)
from app.safety.red_flags import detect_red_flags, build_escalation_response
from app.trace.tracer import trace_event

_PROMPT_DIR = Path(__file__).parent.parent / "prompts"

# 상담 에이전트 전용 파일 로거 — 실제 호출된 툴 + 마커 형식 반영 결과 기록
# (마커는 더 이상 동작을 구동하지 않지만, 반영 여부 확인용으로 출력한다)
_LOG_DIR = Path(__file__).parent.parent.parent / "logs"
_LOG_DIR.mkdir(exist_ok=True)
log = logging.getLogger("counsel_agent")
if not log.handlers:
    log.setLevel(logging.INFO)
    _handler = logging.FileHandler(_LOG_DIR / "counsel_agent.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(_handler)
    log.propagate = False


def _effects_as_markers(effects) -> str:
    """실제 호출된 툴의 결과(Effects)를 기존 마커 형식으로 변환 — 반영 확인용 출력."""
    persona = "\n".join(effects.persona_lines) if effects.persona_lines else "없음"
    intensity = effects.intensity or "없음"
    notes = "; ".join(effects.coach_notes) if effects.coach_notes else "없음"
    return (
        f"페르소나_변경: {persona}\n"
        f"강도_조정: {intensity}\n"
        f"특이사항: {notes}"
    )


def _log_effects(mode: str, user_id: str, messages: list[dict],
                 tool_calls: list[dict], effects, retriggered: str | None) -> None:
    """실제 툴 사용 기반의 반영 결과를 로그로 출력."""
    user_says = "\n".join(f"- {m['content']}" for m in messages if m["role"] == "user")
    log.info("=" * 70)
    log.info("상담 에이전트(%s 모드) — user_id=%s", mode, user_id)
    log.info("[사용자 발화]\n%s", user_says or "없음")
    log.info("[실제 호출된 툴]\n%s",
             json.dumps(tool_calls, ensure_ascii=False, indent=2) if tool_calls else "없음")
    log.info("[툴 기반 반영 결과 — 마커 형식]\n%s", _effects_as_markers(effects))
    log.info("[페르소나 저장] %s", "예" if effects.persona_lines else "아니오")
    log.info("[코칭 재생성] %s", retriggered or "아니오")

def _abs_month_day(m) -> date:
    """'M월 D일' 절대 날짜 → 올해 기준 date. 이미 지났으면 내년으로 추론."""
    month, day = int(m.group(1)), int(m.group(2))
    today = date.today()
    d = date(today.year, month, day)
    if d < today:
        d = date(today.year + 1, month, day)
    return d


_WEEKDAY = {'월': 0, '화': 1, '수': 2, '목': 3, '금': 4, '토': 5, '일': 6}
_KOR_NUM_WEEK = {'일': 1, '이': 2, '삼': 3, '사': 4, '오': 5}


def _week_offset(prefix: str | None) -> int | None:
    """요일 앞 접두어 → 주 단위 오프셋.
    None=이번 주/생략(다가오는 요일), 1=다음 주, 2=다다음 주, N=N주 뒤."""
    if not prefix:
        return None
    p = prefix.strip()
    if '이번' in p:
        return None
    if '다다음' in p:
        return 2
    if '다음' in p or '담주' in p:
        return 1
    m = re.search(r'(\d+)\s*주', p)
    if m:
        return int(m.group(1))
    m = re.match(r'([일이삼사오])\s*주', p)
    if m:
        return _KOR_NUM_WEEK[m.group(1)]
    return None


def _weekday_date(m) -> date:
    """'(다음 주|이번 주|N주 뒤)? X요일' → 절대 날짜.
    오프셋이 있으면 해당 주의 그 요일, 없으면 오늘 기준 다가오는 그 요일."""
    today = date.today()
    wd = _WEEKDAY[m.group(2)]
    off = _week_offset(m.group(1))
    if off is None:
        return today + timedelta(days=(wd - today.weekday()) % 7)
    monday = today - timedelta(days=today.weekday())
    return monday + timedelta(weeks=off, days=wd)


_RELATIVE_DATE_PATTERNS = [
    # M월 D일 (절대 날짜) — 상대 패턴보다 먼저 해석
    (re.compile(r'(\d{1,2})\s*월\s*(\d{1,2})\s*일'), _abs_month_day),
    # (다음 주/이번 주/N주 뒤)? + 요일 — 단독 '다음 주'·'N주 뒤'보다 먼저 해석해 요일까지 흡수
    (re.compile(r'((?:다다음|다음|이번)\s*주|담주|\d+\s*주\s*(?:뒤|후)|[일이삼사오]\s*주(?:일)?\s*(?:뒤|후))?\s*([월화수목금토일])요일'), _weekday_date),
    # N일 뒤/후
    (re.compile(r'(\d+)\s*일\s*(?:뒤|후|내)'), lambda m: date.today() + timedelta(days=int(m.group(1)))),
    # N주 뒤/후
    (re.compile(r'(\d+)\s*주\s*(?:뒤|후|내)'), lambda m: date.today() + timedelta(weeks=int(m.group(1)))),
    # 일주일 뒤/후
    (re.compile(r'일주일\s*(?:뒤|후|내)'), lambda m: date.today() + timedelta(weeks=1)),
    # 이주일 뒤/후
    (re.compile(r'이주일\s*(?:뒤|후|내)'), lambda m: date.today() + timedelta(weeks=2)),
    # N달/개월 뒤/후
    (re.compile(r'(\d+)\s*(?:달|개월)\s*(?:뒤|후|내)'), lambda m: date.today() + relativedelta(months=int(m.group(1)))),
    # 내일
    (re.compile(r'내일'), lambda m: date.today() + timedelta(days=1)),
    # 다음 주
    (re.compile(r'다음\s*주'), lambda m: date.today() + timedelta(weeks=1)),
    # 이번 주말
    (re.compile(r'이번\s*주말'), lambda m: date.today() + timedelta(days=(5 - date.today().weekday()) % 7 or 7)),
    # 다음 달
    (re.compile(r'다음\s*달'), lambda m: date.today() + relativedelta(months=1)),
    # 이번 달 말
    (re.compile(r'이번\s*달\s*말'), lambda m: (date.today() + relativedelta(months=1)).replace(day=1) - timedelta(days=1)),
]


def _resolve_relative_dates(text: str) -> str:
    """상대적 날짜 표현을 YYYY-MM-DD 절대 날짜로 치환."""
    result = text
    for pattern, resolver in _RELATIVE_DATE_PATTERNS:
        def replace_fn(m, r=resolver):
            try:
                return r(m).strftime('%Y-%m-%d')
            except Exception:
                return m.group(0)
        result = pattern.sub(replace_fn, result)
    return result


_INJURY_MARKER = re.compile(r'\[부상 기록 \d{4}-\d{2}-\d{2}\]')

_FALLBACK_INTENSITY_CHOICES = ["딱 좋았어요", "조금 힘들었어요", "너무 쉬웠어요"]
_FALLBACK_DAY_CHOICES = ["바쁜 하루였어요", "평범한 하루였어요", "여유 있었어요"]
_FALLBACK_INJURY_CHOICES = ["이제 안 아파요", "많이 나아졌어요", "비슷한 것 같아요", "더 안 좋아진 것 같아요"]

# 구조화 상담의 고정 선택지 → 결정론적 매핑 (경량 추출 모델 e4b가 마무리 다중답변에서
# 툴 호출을 누락하는 문제를 우회 — 부상/강도 답변은 LLM에 의존하지 않고 직접 해석한다)
_INJURY_ANSWER_MAP = {
    "이제 안 아파요": ("heal", None),
    "많이 나아졌어요": ("status", "호전"),
    "비슷한 것 같아요": ("status", "유지"),
    "더 안 좋아진 것 같아요": ("status", "악화"),
}
_INTENSITY_ANSWER_MAP = {"딱 좋았어요": "유지", "조금 힘들었어요": "하향", "너무 쉬웠어요": "상향"}


def _apply_structured_answers(effects, user_msgs: list[dict], injury_lines: list[str]) -> None:
    """구조화 상담의 부상·강도 답변(고정 선택지)을 결정론적으로 effects에 반영.

    프론트는 부상 답변을 '부위: 선택지' 형식으로 보낸다(CounselingModal).
    LLM 추출이 누락해도 여기서 확실히 기록한다(중복은 건너뜀)."""
    today = date.today().isoformat()
    known = {_injury_label(l) for l in injury_lines}
    for m in user_msgs:
        text = (m.get("content") or "").strip()
        mt = re.match(r'(.+?):\s*(.+)', text)
        if mt and mt.group(1).strip() in known and mt.group(2).strip() in _INJURY_ANSWER_MAP:
            label = mt.group(1).strip()
            kind, status = _INJURY_ANSWER_MAP[mt.group(2).strip()]
            if kind == "heal":
                line = f"[부상 완치 {today}] 부위: {label}"
            else:
                line = f"[부상 회복 확인 {today}] 부위: {label}, 상태: {status}"
                if status == "악화" and not effects.retrigger_reason:
                    effects.retrigger_reason = f"{label} 부상 악화로 인한 루틴 재조정"
            if line not in effects.persona_lines:
                effects.persona_lines.append(line)
        elif text in _INTENSITY_ANSWER_MAP and not effects.intensity:
            effects.intensity = _INTENSITY_ANSWER_MAP[text]


def _injury_label(line: str) -> str:
    """부상 기록 라인에서 부위 이름 추출."""
    m = re.search(r'부위:\s*([^,\n]+)', line)
    return m.group(1).strip() if m else "부상"


def _delete_goal_with_progress(session, goal) -> None:
    """목표 1건과 그 진행 기록을 모두 삭제한다(커밋은 호출부 담당)."""
    session.query(GoalProgress).filter_by(goal_id=goal.id).delete()
    session.delete(goal)


def _save_or_update_goal(user_id: str, g: GoalData) -> LongTermGoal | None:
    """장기 목표를 저장하거나 갱신한다. 한 번에 목표 하나만 추적한다.

    - 활성 목표가 있고 goal_type이 같으면 제공된 필드만 갱신 (후속 답변으로 수치 보강).
    - 활성 목표가 있고 goal_type이 다르며 새 설명(description)이 있으면 → 기존 목표와
      진행 기록을 삭제하고 새 목표로 교체.
    - 활성 목표가 없으면 description이 있을 때만 신규 생성. (수치만 담긴 후속 tool_call로
      빈 목표가 생성되는 것을 방지 → description 없으면 None 반환)
    """
    from datetime import datetime
    session = get_session()
    try:
        existing = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .order_by(LongTermGoal.created_at.desc())
            .first()
        )
        if existing and existing.goal_type == g.goal_type:
            if g.target_value is not None:
                existing.target_value = g.target_value
            if g.current_value is not None:
                existing.current_value = g.current_value
            if g.unit:
                existing.unit = g.unit
            if g.target_date:
                try:
                    existing.target_date = datetime.strptime(g.target_date, "%Y-%m-%d").date()
                except ValueError:
                    pass
            if g.description:
                existing.description = g.description
            session.commit()
            session.refresh(existing)
            return existing
        if existing:
            # goal_type이 다름 → 새 목표일 때만 교체. 설명이 없으면 신규 근거 부족 → 기존 유지.
            if not g.description:
                return existing
            _delete_goal_with_progress(session, existing)
        if not g.description:
            return None   # 신규 생성 근거(설명) 없음 — 무시
        target_date = None
        if g.target_date:
            try:
                target_date = datetime.strptime(g.target_date, "%Y-%m-%d").date()
            except ValueError:
                pass
        goal = LongTermGoal(
            user_id=user_id,
            goal_type=g.goal_type,
            description=g.description,
            target_value=g.target_value,
            current_value=g.current_value,
            unit=g.unit,
            target_date=target_date,
        )
        session.add(goal)
        session.commit()
        session.refresh(goal)
        return goal
    finally:
        session.close()


def _get_incomplete_goal(user_id: str):
    """목표값(target_value)이 비어 progress를 못 그리는 활성 목표를 반환. 없으면 None.

    가장 최근 생성된 미완성 목표 1개를 돌려준다 — 구체화 질문 대상."""
    session = get_session()
    try:
        return (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .filter((LongTermGoal.target_value.is_(None)) | (LongTermGoal.current_value.is_(None)))
            .order_by(LongTermGoal.created_at.desc())
            .first()
        )
    finally:
        session.close()


def _build_goal_clarify_from_goal(goal) -> str:
    """DB 목표 행의 미입력 필드에 따라 LLM에 줄 구체화 지침 생성."""
    questions = []
    unit_sfx = f" ({goal.unit})" if goal.unit else ""
    if goal.current_value is None:
        questions.append(f"현재 측정값{unit_sfx}")
    if goal.target_value is None:
        questions.append(f"목표 수치{unit_sfx} (달성하고 싶은 값)")
    if goal.target_date is None:
        questions.append("달성 희망 기간 (예: 3개월 후, 6월 말까지)")
    if not questions:
        return ""
    return (
        "[장기 목표 구체화 — 매우 중요]\n"
        f"사용자가 '{goal.description}' 목표를 설정했습니다. 진행도를 추적하려면 아래 정보가 필요합니다.\n"
        "한 번에 하나씩, 부드럽게 물어보세요. 특히 '목표 수치'는 반드시 받아내세요:\n"
        + "\n".join(f"- {q}" for q in questions)
    )


def _save_goal_progress(user_id: str, goal_type: str, value: float,
                        unit: str | None, note: str | None) -> dict | None:
    """활성 목표에 진행도를 기록한다.

    성공 시 라우팅된 목표 정보를 dict로 반환한다(답변·로그가 목표의 실제 단위로 말할 수 있게):
    {"description", "value", "unit"(목표 단위), "target", "completed"(달성·삭제됨)}.
    기록할 활성 목표가 없으면 None.
    """
    session = get_session()
    try:
        active = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .all()
        )
        if not active:
            return None
        # 경량 추출 모델(e4b)이 goal_type을 자주 틀린다("96키로"를 custom 구속 대신
        # weight_loss로 분류 등). goal_type이 활성 목표와 일치하면 그대로 쓰되,
        # 일치하지 않고 활성 목표가 하나뿐이면 그 목표로 라우팅한다(추적 대상이 유일 → 모호성 없음).
        goal = next((g for g in active if g.goal_type == goal_type), None)
        if goal is None:
            if len(active) == 1:
                goal = active[0]
            else:
                return None
        # current_value는 시작 baseline → 덮어쓰지 않는다(진행률 계산 기준 보존).
        # 최신 측정값은 GoalProgress 행으로만 남긴다.
        # 단위는 비어 있을 때만 채운다 — 추출 모델이 보낸 잘못된 단위(kg 등)로
        # 이미 설정된 단위(km/h 등)를 덮어쓰지 않도록 보호한다.
        if unit and not goal.unit:
            goal.unit = unit
        session.add(GoalProgress(
            goal_id=goal.id,
            user_id=user_id,
            value=value,
            note=note,
        ))
        # 응답·로그용 정보를 삭제 전에 확보한다(목표의 실제 단위 기준).
        info = {"description": goal.description, "value": value,
                "unit": goal.unit, "target": goal.target_value, "completed": False}
        # 목표 방향(baseline→target)으로 100% 이상 도달하면 추적 종료 → 목표·진행기록 삭제.
        # (이번 마무리 응답의 축하 메시지는 삭제 전 요약을 기준으로 이미 생성된다.)
        if goal.target_value is not None and goal.current_value is not None:
            total = goal.target_value - goal.current_value
            done = value - goal.current_value
            if total != 0 and done / total >= 1.0:
                _delete_goal_with_progress(session, goal)
                info["completed"] = True
        session.commit()
        return info
    finally:
        session.close()


def _get_active_goals_summary(user_id: str) -> str | None:
    """활성 장기 목표 요약 텍스트 반환. 없으면 None."""
    session = get_session()
    try:
        goals = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .all()
        )
        if not goals:
            return None
        lines = []
        for g in goals:
            parts = [f"목표: {g.description}"]
            last = (
                session.query(GoalProgress)
                .filter_by(goal_id=g.id)
                .order_by(GoalProgress.recorded_at.desc())
                .first()
            )
            current = last.value if last else g.current_value
            if current is not None and g.target_value is not None and g.unit:
                remaining = abs(g.target_value - current)
                parts.append(f"현재={current}{g.unit} → 목표={g.target_value}{g.unit} (남은 차이 {remaining:.1f}{g.unit})")
            elif current is not None and g.unit:
                parts.append(f"현재={current}{g.unit}")
            if g.target_date:
                parts.append(f"목표일={g.target_date}")
            lines.append(" / ".join(parts))
        return "\n".join(lines)
    finally:
        session.close()


def _extract_injury_lines(persona: str) -> list[str]:
    """부상 기록 라인을 반환하되, 완치된 부위는 제외."""
    lines = persona.splitlines()
    healed = {
        _injury_label(l)
        for l in lines
        if re.search(r'\[부상 완치', l)
    }
    return [
        l.strip() for l in lines
        if re.search(r'\[부상 기록|\[부상 회복 확인', l)
        and _injury_label(l) not in healed
    ]


def _extract_injury_context(persona: str) -> str | None:
    """페르소나에서 부상 기록·회복 확인 항목만 추출 (완치 부위 제외)."""
    injury_lines = _extract_injury_lines(persona)
    return "\n".join(injury_lines) if injury_lines else None


def _get_main_llm():
    return index_llm(model=settings.ollama_model, temperature=settings.temp_counsel)


def _get_question_llm():
    return index_llm(model=settings.ollama_question_model, temperature=0.8)


def _get_today_plan(user_id: str) -> str:
    session = get_session()
    try:
        record = (
            session.query(CoachingHistory)
            .filter_by(user_id=user_id, date=date.today())
            .order_by(CoachingHistory.created_at.desc())
            .first()
        )
        if not record:
            return "오늘 코칭 플랜 없음"
        data = json.loads(record.plan_json or "{}")
        if "exercises" in data:
            lines = []
            if data.get("goal"):
                lines.append(f"목표: {data['goal']}")
            for ex in data.get("exercises", []):
                opts = ", ".join(f"{k} {v}" for k, v in ex.get("options", {}).items())
                lines.append(f"- {ex['name']} ({opts})" if opts else f"- {ex['name']}")
            if data.get("caution"):
                lines.append(f"주의: {data['caution']}")
            return "\n".join(lines) if lines else "플랜 정보 없음"
        return data.get("plan", "플랜 정보 없음")
    finally:
        session.close()


def _get_today_pghd(user_id: str) -> str:
    session = get_session()
    try:
        stat = (
            session.query(DailyStats)
            .filter_by(user_id=user_id, date=date.today())
            .first()
        )
        if not stat:
            return "오늘 PGHD 데이터 없음"
        return (
            f"걸음수={stat.step_count}, 활동={stat.active_minutes}분, 좌식={stat.sedentary_minutes}분, 수면={stat.sleep_hours}h"
        )
    finally:
        session.close()


def _generate_choices(prompt_file: str, context: str, fallback: list[str]) -> list[str]:
    """gemma4:e4b로 JSON 배열 형태의 선택지 3개 생성."""
    system = (_PROMPT_DIR / prompt_file).read_text(encoding="utf-8")
    llm = _get_question_llm()
    try:
        resp = llm.chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=context),
        ])
        match = re.search(r'\[.*?\]', resp.message.content, re.DOTALL)
        if match:
            choices = json.loads(match.group())
            if isinstance(choices, list) and len(choices) >= 3:
                return [str(c) for c in choices[:3]]
    except Exception:
        pass
    return fallback


def _stream_response(system: str, messages: list[dict]) -> str:
    """메인 LLM으로 응답 스트리밍, 전체 텍스트 반환."""
    llm = _get_main_llm()
    chat_msgs = [ChatMessage(role=MessageRole.SYSTEM, content=system)]
    for m in messages:
        role = MessageRole.USER if m["role"] == "user" else MessageRole.ASSISTANT
        chat_msgs.append(ChatMessage(role=role, content=m["content"]))
    try:
        full_text = ""
        for chunk in llm.stream_chat(chat_msgs):
            if chunk.delta:
                full_text += chunk.delta
                write_token(chunk.delta)
        return full_text
    except Exception as e:
        err = f"⚠️ Ollama 연결 실패: {e}"
        write_token(err)
        return err


def _save_counseling(user_id: str, user_answers: str, full_response: str,
                     rating: int | None, feedback_json: str | None = None):
    session = get_session()
    try:
        session.add(CounselingHistory(
            user_id=user_id,
            message=user_answers,
            response=full_response,
            rating=rating,
            feedback_json=feedback_json,
        ))
        session.commit()
    finally:
        session.close()


def _extract_rating(messages: list[dict]) -> int | None:
    for m in reversed(messages):
        if m["role"] == "user":
            count = m["content"].count("★")
            return count if count else None
    return None


def _general_counsel(state: AgentState, user_msgs: list[dict], context_block: str) -> dict:
    """일반 상담 모드: 운동 Q&A + function-calling 기반 부수효과 처리.

    1) 정보 수집: ReAct 반복 도구 루프 (pghd/gps/rag 관찰 기반 반복 호출)
    2) 추출 패스: 대화를 분석해 부수효과 도구 호출 수집
    3) 부수효과 실행: 페르소나 갱신 / (코칭 재조정 필요 시) coach_agent로 그래프 라우팅
    4) 응답 패스: 따뜻한 답변 스트리밍 (마커 없음)
    """
    from app.agents.react import gather_react_context

    user_id = state["user_id"]
    # ── 0. 정보 수집: LangGraph ReAct 반복 도구 루프 (pghd/gps/rag) ──
    write_status("정보를 살펴보는 중")
    skill_context = gather_react_context(user_id, state["messages"])

    # ── 1. 추출 패스 ──
    write_status("내용을 정리하는 중")
    # 구체화 진행 중인(target_value 미입력) 목표가 있으면, 사용자의 수치 답변을
    # set_long_term_goal로 다시 잡아내도록 추출 모델에 명시적 힌트를 준다.
    incomplete_before = _get_incomplete_goal(user_id)
    extract_ctx = context_block
    if incomplete_before:
        need = []
        if incomplete_before.current_value is None:
            need.append("현재값(current_value)")
        if incomplete_before.target_value is None:
            need.append("목표값(target_value)")
        extract_ctx += (
            f"\n\n[목표 구체화 진행 중] '{incomplete_before.description}' 목표의 "
            f"{'·'.join(need)}이(가) 비어 있습니다. 사용자가 수치(예: 75kg, 65kg)나 기간을 답하면 "
            f"set_long_term_goal을 goal_type='{incomplete_before.goal_type}'와 함께 호출해 "
            f"해당 값을 채우세요. (이때 description은 생략 가능)"
        )
    tool_calls = extract_tool_calls(state["messages"], GENERAL_TOOLS, context=extract_ctx)
    effects = apply_tool_calls(tool_calls, _resolve_relative_dates)

    # ── 2. 부수효과(응답에 필요한 것만 먼저): 장기목표 갱신·구체화·코치 라우팅 ──
    # 페르소나 사실 포착/중복/저장 등 응답 내용과 무관한 무거운 후처리는 응답 뒤로 미룬다(체감 지연↓).
    actions: list[str] = []

    # 장기 목표 처리 — goal_type만 있어도(후속 수치 답변) 기존 목표를 갱신한다.
    goal_clarify_ctx = ""
    if effects.goal:
        g = effects.goal
        if g.goal_type and (g.description or g.target_value is not None
                            or g.current_value is not None or g.target_date):
            saved_goal = _save_or_update_goal(user_id, g)
            if saved_goal:
                actions.append(f"장기 목표 갱신: {saved_goal.description}")
                log.info("장기 목표 저장/갱신 — goal_id=%s, type=%s, target=%s, current=%s",
                         saved_goal.id, saved_goal.goal_type, saved_goal.target_value, saved_goal.current_value)
        if g.is_progress():
            prog = _save_goal_progress(user_id, g.goal_type, g.progress_value, g.unit, g.progress_note)
            if prog:
                u = prog["unit"] or ""
                if prog["completed"]:
                    actions.append(
                        f"'{prog['description']}' 목표 달성({prog['value']}{u})! 축하하고, "
                        f"원하면 다음 목표를 물어보세요")
                else:
                    tgt = f" (목표 {prog['target']}{u})" if prog["target"] is not None else ""
                    actions.append(
                        f"'{prog['description']}' 진행도 기록: {prog['value']}{u}{tgt} "
                        f"— 이 목표의 단위로 공감·격려하세요")
                log.info("진행도 기록 — '%s' value=%s%s completed=%s",
                         prog["description"], prog["value"], u, prog["completed"])

    # 아직 미완성(target_value 등 비어있음) 목표가 있으면 구체화 질문을 이어간다.
    incomplete_after = _get_incomplete_goal(user_id)
    if incomplete_after:
        goal_clarify_ctx = _build_goal_clarify_from_goal(incomplete_after)

    # 코칭 재조정이 필요하면 그래프에서 coach_agent로 이어지도록 표시 (직접 호출 X)
    route_to_coach = bool(effects.retrigger_reason)
    if route_to_coach:
        actions.append("오늘 코칭 플랜을 조정함")

    # 실제 호출된 툴 기반 반영 결과 출력 (확인용)
    _log_effects("일반", user_id, state["messages"], tool_calls, effects, effects.retrigger_reason)

    # ── 3. 응답 패스 (마커 없이 따뜻한 답변) ──
    enriched = context_block
    if skill_context:
        enriched += f"\n\n{skill_context}"
    if goal_clarify_ctx:
        enriched += f"\n\n{goal_clarify_ctx}"
    if actions:
        enriched += "\n\n[방금 처리한 작업 — 답변에 자연스럽게 언급]\n" + "; ".join(actions)
    system = f"{(_PROMPT_DIR / 'counsel_general.txt').read_text(encoding='utf-8')}\n\n{enriched}"
    write_status("답변을 작성하는 중")
    reply = _stream_response(system, state["messages"])

    # ── 4. 지연 부수효과(응답 후): 페르소나 사실 포착·중복게이트·저장 — 사용자 대기와 무관 ──
    persona_now = load_persona(user_id) or ""
    resolved_goal_line = None
    # 메타 자율성(루프 닫기): 활성 탐색 목표가 있으면 이번 대화에서 알게 된 걸 포착하고 목표를 해소.
    expl_goals = extract_section(persona_now, EXPLORATION_HEADER)
    if expl_goals and not state.get("exploration_resolved"):   # 세션당 해소 최대 1개
        learned, resolved = _capture_goal_learning(expl_goals[0].lstrip("- ").strip(), user_msgs)
        if learned:
            effects.persona_lines.append(learned)
            resolved_goal_line = expl_goals[0]   # 알아냈으면 즉시 해소 → 같은 질문 반복 방지
        elif resolved:
            resolved_goal_line = expl_goals[0]

    if effects.has_persona_change() or resolved_goal_line:
        new_facts = filter_new_facts(persona_now, effects.persona_lines) if effects.persona_lines else []
        body = split_body(persona_now)
        exploration = [g for g in extract_section(persona_now, EXPLORATION_HEADER) if g != resolved_goal_line]
        history = extract_section(persona_now, HISTORY_HEADER)
        if new_facts:
            body += f"\n\n[일반상담 업데이트 {date.today()}]\n" + "\n".join(new_facts)
        if new_facts or resolved_goal_line:
            save_persona(user_id, rebuild_persona(body, exploration, history))
            compress_persona_if_needed(user_id)
        if resolved_goal_line:
            log.info("탐색 목표 해소: %s", resolved_goal_line)

    # ── 5. 저장 ──
    feedback_json = None
    if effects.persona_lines or effects.retrigger_reason or effects.coach_notes:
        # "feedback" 키: 이후 /coach/trigger·cron 재생성이 사용자 요청을 읽을 수 있도록
        # build_feedback()(강도_조정/특이사항)에 retrigger 사유를 보강해 저장한다.
        fb = effects.build_feedback()
        if effects.retrigger_reason and (not fb or "특이사항" not in fb):
            fb = (fb + "\n" if fb else "") + f"특이사항: {effects.retrigger_reason}"
        feedback_json = json.dumps({
            "feedback": fb,
            "tool_calls": tool_calls,
            "persona_lines": effects.persona_lines,
            "retrigger_reason": effects.retrigger_reason,
            "notes": effects.coach_notes,
        }, ensure_ascii=False)
    user_answers = " | ".join(m["content"] for m in user_msgs)
    _save_counseling(user_id, user_answers, reply, None, feedback_json=feedback_json)

    result: dict = {
        "messages": [{"role": "assistant", "content": reply}],
        "persona_updated": effects.has_persona_change(),
    }
    if resolved_goal_line:
        result["exploration_resolved"] = True   # 이번 세션 해소 1회 도달 → 이후 턴은 추가 해소 안 함
    if route_to_coach:
        # 그래프가 coach_agent로 이어지도록 — 코치는 이 피드백을 읽어 플랜을 재생성
        result["next_node"] = "coach_agent"
        result["counsel_feedback"] = f"특이사항: {effects.retrigger_reason}"
    return result


_GAP_PRIORITY = [
    "자기 인식 장벽", "동기 유형", "사회적 성향", "스트레스 대처", "목표 스타일",
    "건강 상태", "디지털 활용", "직업 및 생활패턴", "행동 패턴", "코칭 접근법 권장",
]


_LOW_CONF = re.compile(r'〔[^〕]*(?:추론|없음)[^〕]*〕')   # 〔확신: 추론〕·〔추론〕 등 형식 변형 모두 매칭


def _pick_knowledge_gap(persona: str) -> str | None:
    """확신이 낮은(추론·미파악) 또는 아직 평가 안 된(무태그) 축 중 코칭에 유용한 하나를 고른다.

    명시적 저확신(추론/미파악)을 우선하고, 그게 없으면 확신도 미평가(무태그) 축을 고른다(A안:
    무태그=확신도 미평가도 '모르는 것'으로 보고 점진 확인)."""
    low, untagged = set(), set()
    for line in persona.splitlines():
        for lbl in _GAP_PRIORITY:
            if line.startswith(lbl + ":"):
                val = line[len(lbl) + 1:]
                if _LOW_CONF.search(val) or "미파악" in val:
                    low.add(lbl)
                elif "〔확신" not in val:
                    untagged.add(lbl)
                break
    for lbl in _GAP_PRIORITY:
        if lbl in low:
            return lbl
    for lbl in _GAP_PRIORITY:
        if lbl in untagged:
            return lbl
    return None


def _pick_autonomous_goal(persona: str) -> str | None:
    """이번 상담의 자율 탐색 목표. 강화가 세운 [탐색 목표]를 우선하고, 없으면 저확신/무태그 축으로 폴백."""
    goals = extract_section(persona, EXPLORATION_HEADER)
    if goals:
        return goals[0].lstrip("- ").strip()
    gap = _pick_knowledge_gap(persona)
    return f"페르소나의 '{gap}'이(가) 아직 불확실(또는 미평가)" if gap else None


def _capture_goal_learning(goal_text: str, user_msgs: list[dict]) -> tuple[str | None, bool]:
    """활성 탐색 목표에 대해 이번 대화에서 알게 된 사실과 해소 여부를 LLM이 판정(루프 닫기).

    일반 추출(e4b)이 동기·의도성 정보를 놓치는 것을 보완 — 목표에 연동해 확실히 포착한다."""
    convo = "\n".join(m.get("content", "") for m in user_msgs[-5:] if m.get("content"))
    if not convo.strip():
        return None, False
    system = (_PROMPT_DIR / "goal_capture.txt").read_text(encoding="utf-8")
    user = f"[탐색 목표]\n{goal_text}\n\n[사용자 발화]\n{convo}"
    try:
        out = (_get_question_llm().chat([   # 경량 e4b — 두 줄(사실/상태) 판정은 단순해 속도 우선
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=user),
        ]).message.content or "").strip()
    except Exception:
        return None, False
    fact, resolved = None, False
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("사실:"):
            v = s.split(":", 1)[1].strip()
            if v and v != "없음":
                fact = v
        elif s.startswith("상태:"):
            resolved = ("해소" in s) and ("미해소" not in s)
    return fact, resolved


def _handle_escalation(user_id: str, user_msgs: list[dict], flags) -> dict:
    """급성 위험 신호 감지 시: 일반 응답 대신 고정 안전 응답으로 분기한다(A-2).

    - 토큰 스트리밍으로 안전 메시지를 내보내고 escalation 이벤트를 앱에 전달.
    - 감사용으로 상담 기록을 남기고, 다음 코칭이 보수적으로 나오도록 feedback에 표시.
    - 페르소나 갱신·도구 추출·코치 라우팅은 건너뛴다(안전 우선, 부수효과 없음).
    """
    last = user_msgs[-1]["content"] if user_msgs else ""
    msg = build_escalation_response(flags)
    cats = [f.category for f in flags]
    labels = [f.label for f in flags]

    write_status("안전 확인 중")
    write_token(msg)
    write_event({"type": "escalation", "categories": cats, "labels": labels})
    trace_event("escalation", categories=cats, labels=labels, utterance=last[:200])
    log.warning("=" * 70)
    log.warning("[에스컬레이션] user=%s — 위험 신호 %s | 발화=%r", user_id, cats, last[:120])

    # 다음 코칭이 위험 신호를 인지해 보수적으로 재구성되도록 feedback에 명시(코치가 읽음).
    feedback_json = json.dumps({
        "feedback": ("특이사항: 최근 운동 중 급성 위험 증상(" + ", ".join(labels) +
                     ") 보고로 에스컬레이션함 — 다음 플랜은 강도를 크게 낮추고 의료 확인 전까지 보수적으로"),
        "escalation": cats,
    }, ensure_ascii=False)
    _save_counseling(user_id, last, msg, None, feedback_json=feedback_json)

    return {"messages": [{"role": "assistant", "content": msg}]}


def counsel_agent_node(state: AgentState) -> dict:
    """
    자동 모드 (첫 메시지=="시작"): 3단계 상담 (강도 질문 → 하루 질문 → 마무리)
    일반 모드: 운동 Q&A, 코칭 조정 요청 처리
    """
    user_id = state["user_id"]
    user_msgs = [m for m in state["messages"] if m["role"] == "user"]

    # ── 안전 게이트(A-2): 급성 위험 신호는 어떤 상담 분기보다 먼저, 결정론적으로 처리 ──
    if user_msgs:
        red_flags = detect_red_flags(user_msgs[-1]["content"])
        if red_flags:
            return _handle_escalation(user_id, user_msgs, red_flags)

    persona = load_persona(user_id) or "페르소나 없음"
    today_plan = state.get("coaching_plan") or _get_today_plan(user_id)
    today_pghd = _get_today_pghd(user_id)

    session = get_session()
    try:
        ch = (
            session.query(CoachingHistory)
            .filter_by(user_id=user_id, date=date.today())
            .order_by(CoachingHistory.created_at.desc())
            .first()
        )
        completion_status = ch.completion_status if ch else "pending"
    finally:
        session.close()

    injury_ctx = _extract_injury_context(persona)
    injury_lines = _extract_injury_lines(persona)
    active_goals_summary = _get_active_goals_summary(user_id)
    _today = date.today()
    _weekday = "월화수목금토일"[_today.weekday()]
    context_block = (
        f"[오늘 날짜] {_today.isoformat()} ({_weekday}요일) "
        f"— '오늘/내일/이번주/다음주' 등 상대 표현은 이 날짜를 기준으로 해석\n\n"
        f"[사용자 페르소나]\n{persona}\n\n"
        f"[오늘의 코칭 플랜]\n{today_plan}\n\n"
        f"[운동 완료 여부]\n{'완료로 표시됨' if completion_status == 'done' else '완료 표시 없음 (앱에서 완료 처리되지 않았을 뿐, 사용자가 운동을 했을 수 있음)'}\n\n"
        f"[오늘 PGHD]\n{today_pghd}"
        + (f"\n\n[최근 부상 이력]\n{injury_ctx}" if injury_ctx else "")
        + (f"\n\n[장기 목표 현황]\n{active_goals_summary}\n"
           f"※ 사용자가 목표 관련 측정값(체중·체지방·기록 등)을 말하면 자연스럽게 공감하고 진행도로 기록하세요.\n"
           f"※ 마무리 상담이라면 오늘의 목표 측정값을 부드럽게 한 번 물어봐 추적을 이어가세요."
           if active_goals_summary else "")
    )

    # 메타 자율성(자율 탐색): 강화가 세운 [탐색 목표]를 우선, 없으면 불확실/미평가 축을 이번 대화 목표로.
    # 대화 피로 방지: 직전 턴이 질문으로 끝났거나, 이번 세션에서 이미 1개 해소했으면 자율 목표를 주입하지 않는다.
    _last_assistant = next((m["content"] for m in reversed(state["messages"]) if m["role"] == "assistant"), "")
    _suppress = _last_assistant.rstrip().endswith("?") or state.get("exploration_resolved")
    _goal = None if _suppress else _pick_autonomous_goal(persona)
    if _goal:
        context_block += (
            f"\n\n[이번 상담 자율 목표]\n{_goal}\n"
            f"이 목표와 조금이라도 닿는 실마리가 보이면 놓치지 말고 자연스럽게 따라가 가볍게 한 가지 확인하세요. "
            f"단정·심문은 금지하고 경험·상황으로 유도합니다(질문은 한 턴에 하나)."
        )

    # 첫 메시지가 "시작"이 아니면 일반 상담
    first_user_content = user_msgs[0]["content"].strip() if user_msgs else ""
    if first_user_content != "시작":
        return _general_counsel(state, user_msgs, context_block)

    # phase: 세션 내 누적된 사용자 발화 수.
    # 상담 thread는 앱의 session_id(모달 1회 오픈) 단위로 묶여 체크포인터에 누적되므로
    # state["messages"]가 해당 세션의 진실 소스다. session_id가 세션 격리를 보장한다.
    phase = len(user_msgs)

    # 부상이 2개 이상이면 한 번에 한 부위씩 순차로 묻는다.
    # 진행 순서: [부상1] … [부상n] → [강도] → [하루] → [마무리]
    n_inj = len(injury_lines)
    intensity_phase = n_inj + 1   # 부상이 없으면 1
    day_phase = n_inj + 2         # 부상이 없으면 2

    # ── 부상 확인 단계 (phase 1..n_inj): 부상 1개씩 순차 질문 ─────────────────
    if n_inj >= 1 and 1 <= phase <= n_inj:
        target = injury_lines[phase - 1]
        label = _injury_label(target)
        ask_block = (
            f"{context_block}\n\n"
            f"[이번 응답 지침 — 매우 중요]\n"
            f"- 지금은 '{label}' 부위 하나의 오늘 상태만 물어봅니다.\n"
            f"- 운동 강도·하루 일과·다른 부위는 절대 언급하거나 묻지 마세요.\n"
            + ("- 직전 사용자 답변(부상 상태)에 한 문장만 짧게 공감한 뒤 질문하세요.\n" if phase > 1 else "")
        )
        if phase == 1:
            system = f"{(_PROMPT_DIR / 'counsel_phase0.txt').read_text(encoding='utf-8')}\n\n{ask_block}"
            response_text = _stream_response(system, [{"role": "user", "content": "상담 시작"}])
        else:
            system = f"{(_PROMPT_DIR / 'counsel_phase1_injury.txt').read_text(encoding='utf-8')}\n\n{ask_block}"
            response_text = _stream_response(system, state["messages"])
        write_event({"type": "injury_choices",
                     "injuries": [{"label": label, "options": list(_FALLBACK_INJURY_CHOICES)}]})
        return {"messages": [{"role": "assistant", "content": response_text}]}

    # ── 강도 질문 (phase == intensity_phase) ────────────────────────────────
    if phase == intensity_phase:
        if n_inj >= 1:
            # 마지막 부상 답변에 공감 + 강도 질문
            system = f"{(_PROMPT_DIR / 'counsel_phase1_injury.txt').read_text(encoding='utf-8')}\n\n{context_block}"
            response_text = _stream_response(system, state["messages"])
        else:
            # 부상 없음: 오늘 요약 + 강도 질문
            system = f"{(_PROMPT_DIR / 'counsel_phase0.txt').read_text(encoding='utf-8')}\n\n{context_block}"
            response_text = _stream_response(system, [{"role": "user", "content": "상담 시작"}])
        write_event({"type": "choices", "options": list(_FALLBACK_INTENSITY_CHOICES)})
        return {"messages": [{"role": "assistant", "content": response_text}]}

    # ── 하루 질문 (phase == day_phase): 강도 답변 공감 + 하루 질문 ────────────
    if phase == day_phase:
        system = f"{(_PROMPT_DIR / 'counsel_phase1.txt').read_text(encoding='utf-8')}\n\n{context_block}"
        response_text = _stream_response(system, state["messages"])
        write_event({"type": "choices", "options": list(_FALLBACK_DAY_CHOICES)})
        return {"messages": [{"role": "assistant", "content": response_text}]}

    # ── Phase 3+(부상 없음) / Phase 4+(부상 있음): 마무리 + 페르소나 갱신 ────
    # 1) 추출 패스: 강도 피드백·특이사항·페르소나 변경을 도구 호출로 수집
    write_status("오늘 상담을 정리하는 중")
    tool_calls = extract_tool_calls(state["messages"], FINALE_TOOLS, context=context_block)
    effects = apply_tool_calls(tool_calls, _resolve_relative_dates)
    # 구조화 부상·강도 답변은 결정론적으로 반영 (e4b 추출 누락 방지)
    _apply_structured_answers(effects, user_msgs, injury_lines)

    # 장기 목표 진행도 — 코치가 플랜 끝에 물어본 측정값을 마무리 상담에서 답할 수 있다
    if effects.goal:
        g = effects.goal
        if g.is_new_goal():
            _save_or_update_goal(user_id, g)
            log.info("[마무리] 장기 목표 저장 — type=%s", g.goal_type)
        if g.is_progress():
            prog = _save_goal_progress(user_id, g.goal_type, g.progress_value, g.unit, g.progress_note)
            if prog:
                log.info("[마무리] 진행도 기록 — '%s' value=%s%s completed=%s",
                         prog["description"], prog["value"], prog["unit"] or "", prog["completed"])

    persona_updated = False
    if effects.has_persona_change():
        # 중복 전담 4b 게이트: 이미 페르소나에 있는 사실은 거른다(구조화 이벤트는 통과).
        effects.persona_lines = filter_new_facts(persona, effects.persona_lines)
        if effects.persona_lines:
            block = "\n".join(effects.persona_lines)
            updated = f"{persona}\n\n[상담 업데이트 {date.today()}]\n{block}"
            save_persona(user_id, updated)
            compress_persona_if_needed(user_id)
            persona_updated = True

    feedback = effects.build_feedback() or "피드백 없음"

    # 실제 호출된 툴 기반 반영 결과 출력 (확인용)
    _log_effects("마무리", user_id, state["messages"], tool_calls, effects, None)

    # 2) 응답 패스: 따뜻한 마무리 메시지만 스트리밍 (내부 피드백 노출 없음)
    system = f"{(_PROMPT_DIR / 'counsel.txt').read_text(encoding='utf-8')}\n\n{context_block}"
    reply = _stream_response(system, state["messages"])

    feedback_json = json.dumps({
        "feedback": feedback,
        "intensity": effects.intensity,
        "notes": effects.coach_notes,
        "persona_lines": effects.persona_lines,
    }, ensure_ascii=False)
    user_answers = " | ".join(m["content"] for m in user_msgs)
    rating = _extract_rating(state["messages"])
    _save_counseling(user_id, user_answers, reply, rating, feedback_json=feedback_json)

    return {
        "counsel_feedback": feedback,
        "persona_updated": persona_updated,
        "messages": [{"role": "assistant", "content": reply}],
    }
