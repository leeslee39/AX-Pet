import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path
from llama_index.core.llms import ChatMessage, MessageRole
from app.llm import index_llm
from app.graph.state import AgentState
from app.rag.persona_store import load_persona
from app.agents.react import gather_react_context
from app.db.sql_store import get_session, User, DailyStats, CoachingHistory, CounselingHistory, LongTermGoal, GoalProgress
from app.config import settings
from app.utils.streaming import write_token, write_event
from app.utils.activity_classifier import get_activity_level_hint
from app.trace.tracer import trace_event

_PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "coach.txt"
_FEEDBACK_MARKER = "페르소나_변경:"

# 코치 에이전트 전용 파일 로거 — 입력 컨텍스트 + 모델 사고과정(CoT) + 출력 기록
_LOG_DIR = Path(__file__).parent.parent.parent / "logs"
_LOG_DIR.mkdir(exist_ok=True)
log = logging.getLogger("coach_agent")
if not log.handlers:
    log.setLevel(logging.INFO)
    _handler = logging.FileHandler(_LOG_DIR / "coach_agent.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(_handler)
    log.propagate = False


def _get_llm():
    return index_llm(
        model=settings.ollama_model,
        temperature=settings.temp_coach,
        thinking=settings.ollama_think,   # config 토글 (기본 False=빠름). CoT 필요 시 .env에서 켜기
    )


def _load_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def _get_recent_pghd(user_id: str, days: int = 7) -> tuple[str, str]:
    """최근 PGHD 텍스트와 활동 강도 참고값을 함께 반환."""
    session = get_session()
    start = date.today() - timedelta(days=days)
    stats = (
        session.query(DailyStats)
        .filter(DailyStats.user_id == user_id, DailyStats.date >= start)
        .order_by(DailyStats.date)
        .all()
    )
    session.close()
    if not stats:
        return "최근 PGHD 데이터 없음", "데이터 부족 (강도 자율 판단)"
    pghd_text = "\n".join(
        f"{s.date}: 걸음수={s.step_count}, 활동={s.active_minutes}분, 좌식={s.sedentary_minutes}분, 수면={s.sleep_hours}h"
        for s in stats
    )
    level_hint = get_activity_level_hint(stats)
    return pghd_text, level_hint


def _get_recent_feedback(user_id: str) -> str:
    """counseling_history에서 가장 최근 상담의 코치 피드백을 가져온다.

    function-calling 결과(feedback_json)를 우선 사용하고,
    없으면 옛 마커 기반 기록(response 내 마커)을 폴백으로 파싱한다.
    """
    session = get_session()
    record = (
        session.query(CounselingHistory)
        .filter_by(user_id=user_id)
        .order_by(CounselingHistory.timestamp.desc())
        .first()
    )
    session.close()
    if not record:
        return "이전 상담 피드백 없음"

    # 신규: 구조화 피드백 (function-calling)
    if record.feedback_json:
        try:
            data = json.loads(record.feedback_json)
            fb = data.get("feedback")
            if fb and fb != "피드백 없음":
                return fb
        except Exception:
            pass

    # 폴백: 옛 마커 파싱 (하위 호환)
    if record.response and _FEEDBACK_MARKER in record.response:
        return record.response[record.response.index(_FEEDBACK_MARKER):]
    return "이전 상담 피드백 없음"


def _parse_plan_json(text: str) -> dict:
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if not match:
        return {"raw": text}
    block = match.group()
    try:
        return json.loads(block)
    except json.JSONDecodeError:
        pass
    # 1차 결정론 복구: LLM이 중첩 객체의 여는 '{' 를 빠뜨리는 흔한 오류
    # (예: `"options":\n  "reps": 10`)를 보정한다. 값이 객체여야 하는데
    # 키('"x":') 가 바로 오면 여는 '{' 를 끼워넣는다.
    repaired = re.sub(r'(:\s*)(\n\s*"[^"]+"\s*:)', r'\1{\2', block)
    if repaired != block:
        try:
            return json.loads(repaired)
        except json.JSONDecodeError:
            pass
    return {"raw": text}


def _repair_plan_json_with_llm(llm, raw: str) -> dict:
    """결정론 복구도 실패하면 LLM에 '유효한 JSON만' 다시 내놓게 한 번 요청한다."""
    prompt = (
        "다음은 깨진 JSON이다. 내용은 절대 바꾸지 말고 문법 오류만 고쳐서 "
        "유효한 JSON 객체 하나만 출력하라. 코드펜스·설명 없이 JSON만:\n\n" + raw
    )
    try:
        resp = llm.chat([ChatMessage(role=MessageRole.USER, content=prompt)])
        fixed = _parse_plan_json(str(resp.message.content))
        if "raw" not in fixed:
            log.info("[플랜 JSON LLM 복구 성공]")
            return fixed
    except Exception as e:
        log.warning("플랜 JSON LLM 복구 실패: %s", e)
    return {"raw": raw}


def _get_recent_plan(user_id: str) -> str:
    """가장 최근 코칭 플랜을 읽기 좋은 텍스트로 반환."""
    session = get_session()
    record = (
        session.query(CoachingHistory)
        .filter_by(user_id=user_id)
        .order_by(CoachingHistory.created_at.desc())
        .first()
    )
    session.close()
    if not record or not record.plan_json:
        return "이전 코칭 플랜 없음"
    try:
        data = json.loads(record.plan_json)
    except Exception:
        return "이전 코칭 플랜 없음"
    if "exercises" not in data:
        return "이전 코칭 플랜 없음"
    lines = []
    if data.get("goal"):
        lines.append(f"목표: {data['goal']}")
    for ex in data.get("exercises", []):
        opts = ", ".join(f"{k} {v}" for k, v in ex.get("options", {}).items())
        lines.append(f"- {ex['name']} ({opts})" if opts else f"- {ex['name']}")
    if data.get("caution"):
        lines.append(f"주의: {data['caution']}")
    return "\n".join(lines) if lines else "이전 코칭 플랜 없음"


# 식습관 미션 카테고리 — coach.txt 의 목록과 일치해야 한다.
_DIET_CATEGORIES = ("vegetables", "protein", "fruit", "wholegrain", "low_sugar", "home_cooked")
_DIET_AVOID_DAYS = 3   # 최근 며칠치 카테고리를 오늘 후보에서 뺄지


def _get_recent_diet_missions(user_id: str, days: int = 7) -> tuple[str, list[str]]:
    """최근 days일 식습관 미션 이력 → (표시용 텍스트, 오늘 피해야 할 카테고리 목록).

    LLM 은 과거 플랜을 기억하지 못하므로 이력을 직접 넣어줘야 카테고리를 순환할 수 있다.
    최근 _DIET_AVOID_DAYS 일에 쓴 카테고리는 후보에서 제외한다(전체 6종이라 항상 3종 이상 남음).
    """
    today = date.today()
    since = today - timedelta(days=days)
    session = get_session()
    try:
        # 오늘 것은 제외 — 지금 생성 중인 플랜이라, 재트리거 때 자기 자신을 배제하면 안 된다.
        records = (
            session.query(CoachingHistory)
            .filter(CoachingHistory.user_id == user_id,
                    CoachingHistory.date >= since, CoachingHistory.date < today)
            .order_by(CoachingHistory.date.desc())
            .all()
        )
        rows = [(r.date, r.plan_json) for r in records]
    finally:
        session.close()

    lines: list[str] = []
    seen_dates: set = set()
    avoid: list[str] = []
    for day, plan_json in rows:
        if not plan_json or day in seen_dates:
            continue
        try:
            mission = (json.loads(plan_json) or {}).get("diet_mission")
        except Exception:
            continue
        if not isinstance(mission, dict):
            continue
        seen_dates.add(day)
        cat = mission.get("category") or "?"
        lines.append(f"- {day.isoformat()}: {cat} — {mission.get('title', '')}")
        if len(seen_dates) <= _DIET_AVOID_DAYS and cat in _DIET_CATEGORIES and cat not in avoid:
            avoid.append(cat)

    return ("\n".join(lines) if lines else "이전 식습관 미션 없음"), avoid


# ── 자율 개입 억제 게이트(C-1): 정당한 휴식 사유를 읽어 오발동을 막는다 ──────────
_SCHEDULE_RE = re.compile(r'\[일정 특이사항 (\d{4}-\d{2}-\d{2})\]')
_INJ_LABEL_RE = re.compile(r'부위:\s*([^,\n\]]+)')


def _scheduled_rest_dates(persona: str) -> set:
    """페르소나 [일정 특이사항 YYYY-MM-DD]의 날짜 집합(출장·회식·병원 등 운동이 어려운 날)."""
    out: set = set()
    for m in _SCHEDULE_RE.finditer(persona or ""):
        try:
            out.add(date.fromisoformat(m.group(1)))
        except ValueError:
            pass
    return out


def _active_injury(persona: str) -> str | None:
    """[부상 기록]/[부상 회복 확인]이 있고 대응되는 [부상 완치]가 없는 미해결 부상 부위(첫 건)."""
    records: set = set()
    healed: set = set()
    for line in (persona or "").splitlines():
        if "[부상 기록" in line or "[부상 회복 확인" in line:
            mm = _INJ_LABEL_RE.search(line)
            if mm:
                records.add(mm.group(1).strip())
        elif "[부상 완치" in line:
            mm = _INJ_LABEL_RE.search(line)
            if mm:
                healed.add(mm.group(1).strip())
    active = [p for p in records if p not in healed]
    return active[0] if active else None


def _adherence_gap(plan_days: list[tuple], sched_dates: set, min_days: int = 3) -> tuple[bool, int]:
    """이행 끊김 판정(순수 함수, DB 무관 → 단위 테스트 가능).

    plan_days: [(date, engaged: bool)] — engaged = 완료 표시 or PGHD 활동.
    전무(어느 날도 engaged 아님)이면서, '일정 특이사항'으로 설명되지 않는 무활동일이
    min_days 이상일 때만 (True, 설명불가일수). 그 외엔 (False, n).
    """
    if len(plan_days) < min_days:
        return False, 0
    if any(engaged for _, engaged in plan_days):
        return False, 0
    unexplained = [d for d, _ in plan_days if d not in sched_dates]
    return len(unexplained) >= min_days, len(unexplained)


def _recent_escalation(session, user_id: str, start) -> bool:
    """윈도우 내 급성 위험 신호(A-2 에스컬레이션) 보고가 있었는지. 있으면 개입 억제(의료 우선)."""
    rows = (
        session.query(CounselingHistory)
        .filter(CounselingHistory.user_id == user_id, CounselingHistory.timestamp >= start)
        .all()
    )
    for r in rows:
        if not r.feedback_json:
            continue
        try:
            if json.loads(r.feedback_json).get("escalation"):
                return True
        except Exception:
            continue
    return False


def _suppress(user_id: str, reason: str) -> tuple[bool, str]:
    """개입을 억제하고 감사용 로그·트레이스를 남긴다(침묵 억제 금지 — 왜 안 했는지 기록)."""
    log.info("[자율 개입 억제] user=%s — %s", user_id, reason)
    trace_event("autonomy_suppressed", user_id=user_id, reason=reason)
    return False, ""


def _should_intervene(user_id: str, days: int | None = None) -> tuple[bool, str]:
    """메타 자율성(개입 시점): 정해진 스케줄 밖이라도 선제 개입이 필요한지 스스로 판단한다.

    이행 끊김·목표 정체를 결정론적으로 감지하되, **정당한 휴식 사유**(부상 회복·예정된
    일정·최근 위험신호 보고)는 억제해 오발동을 막는다(C-1). 개입 실행은 호출부(스케줄러) 몫."""
    days = days or settings.intervene_window_days
    persona = load_persona(user_id) or ""
    session = get_session()
    try:
        start = date.today() - timedelta(days=days)
        today = date.today()

        # ── 윈도우 단위 억제: 의료 우선 / 부상 회복 중에는 어떤 개입도 보류 ──
        if _recent_escalation(session, user_id, start):
            return _suppress(user_id, "최근 급성 위험 신호(에스컬레이션) 보고 — 의료 우선, 개입 보류")
        injured = _active_injury(persona)
        if injured:
            return _suppress(user_id, f"'{injured}' 부상 회복 중 — 활동 저하는 정당, 개입 보류")

        plans = (
            session.query(CoachingHistory)
            .filter(CoachingHistory.user_id == user_id,
                    CoachingHistory.date >= start, CoachingHistory.date < today)
            .order_by(CoachingHistory.date)
            .all()
        )
        stats = {
            s.date: s for s in session.query(DailyStats)
            .filter(DailyStats.user_id == user_id, DailyStats.date >= start).all()
        }
        # 이행 끊김: 충분한 플랜이 있는데 완료 표시도, 실제 PGHD 활동도 전무할 때만.
        # (pending이어도 PGHD에 활동이 있으면 '표시만 안 한 것'이므로 개입하지 않음)
        # + 예정된 일정(출장·회식 등)이 있는 날은 무활동을 설명하므로 제외한다(C-1).
        sched = _scheduled_rest_dates(persona)
        plan_days = [
            (p.date, (p.completion_status == "done" or _day_active(stats.get(p.date))))
            for p in plans
        ]
        zero_engagement = bool(plans) and not any(engaged for _, engaged in plan_days)
        gap, n_unexplained = _adherence_gap(plan_days, sched)
        if gap:
            return True, (f"최근 {days}일 중 일정으로 설명되지 않는 무활동 {n_unexplained}일 — "
                          f"완료 표시·활동 신호가 모두 없음, 선제 응원과 문턱 낮춘 플랜이 필요")
        if len(plans) >= 3 and zero_engagement:
            # 전무하지만 예정된 일정으로 설명됨 → 오발동 억제
            return _suppress(user_id, f"무활동이 예정 일정으로 설명됨(설명불가 {n_unexplained}일 < 3) — 개입 보류")

        # 목표 정체: 활성 목표의 마지막 진행 기록이 오래됨
        goal = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .order_by(LongTermGoal.created_at.desc())
            .first()
        )
        if goal:
            last = (
                session.query(GoalProgress)
                .filter_by(goal_id=goal.id)
                .order_by(GoalProgress.recorded_at.desc())
                .first()
            )
            if last:
                stall = (date.today() - last.recorded_at.date()).days
                if stall >= 10:
                    return True, f"'{goal.description}' 목표 진행이 {stall}일째 정체 — 선제 점검 필요"
    finally:
        session.close()
    return False, ""


def _day_active(stat) -> bool:
    """그날 PGHD에 의미 있는 활동이 있었는지(객관 신호)."""
    if not stat:
        return False
    return (stat.active_minutes or 0) >= 20 or (stat.step_count or 0) >= 4000


# 이행도 가중치: 객관 활동(PGHD)을 주로 보고(60%), 앱 완료 표시(40%)로 보정.
# 'pending'은 표시를 안 했을 뿐 실제 운동했을 수 있어 완료 표시만으론 과소평가되므로 PGHD에 더 무게.
_W_PGHD, _W_DONE = 0.6, 0.4


def _adherence_score(plans, stats) -> float | None:
    """플랜 날들에 대한 가중 이행도 = PGHD 활동 60% + 완료 표시 40%. (0~1, 플랜 없으면 None)"""
    if not plans:
        return None
    done = sum(1 for p in plans if p.completion_status == "done") / len(plans)
    active = sum(1 for p in plans if _day_active(stats.get(p.date))) / len(plans)
    return _W_PGHD * active + _W_DONE * done


def _coaching_effectiveness(user_id: str, days: int | None = None) -> str:
    """'내 코칭이 먹히고 있나'를 자가평가한다(메타인지).

    이행도 = PGHD 활동 60% + 앱 완료 표시 40%의 가중 점수. (완료 표시 누락이 실제 미이행과
    다를 수 있어 객관 활동에 더 무게) 최근 settings.coaching_eval_window_days일을 기준으로 하고,
    플랜이 settings.coaching_eval_min_days일 미만이면 단정하지 않고 '판단 보류'."""
    days = days or settings.coaching_eval_window_days
    session = get_session()
    try:
        start = date.today() - timedelta(days=days)
        today = date.today()
        plans = (
            session.query(CoachingHistory)
            .filter(CoachingHistory.user_id == user_id,
                    CoachingHistory.date >= start, CoachingHistory.date < today)  # 오늘은 자연히 pending이라 제외
            .order_by(CoachingHistory.date)
            .all()
        )
        stats = {
            s.date: s for s in session.query(DailyStats)
            .filter(DailyStats.user_id == user_id, DailyStats.date >= start).all()
        }
    finally:
        session.close()

    if len(plans) < settings.coaching_eval_min_days:
        return f"데이터 부족(최근 {days}일 중 플랜 {len(plans)}일) — 효과 판단 보류"

    overall = _adherence_score(plans, stats)
    mid = len(plans) // 2
    early = _adherence_score(plans[:mid], stats) or 0.0
    late = _adherence_score(plans[mid:], stats) or 0.0
    pct = round(overall * 100)
    head = f"최근 {days}일 이행도 {pct}% (PGHD 60%·완료표시 40% 가중)"

    if overall >= 0.6:
        return f"{head} — 현재 접근법이 잘 작동 중. 유지·점진 강화."
    if late > early + 0.15:
        return f"{head} (개선 중) — 방향이 맞으니 지금 접근법 유지."
    if late < early - 0.15:
        return (f"{head} (하락 중) — 현재 접근법 효과 약화 신호. "
                f"같은 패턴 반복 말고 강도·종목·동기부여 방식을 바꿔보세요.")
    if overall < 0.35:
        return (f"{head} (지속적으로 낮음) — 현재 접근법이 안 먹히는 중. "
                f"전략 전환 필요(더 짧게·더 쉽게·다른 동기 프레이밍 등).")
    return f"{head} — 보통. 작은 변화로 실행 문턱을 더 낮춰보세요."


def _get_user_safety(user_id: str) -> tuple[str, str]:
    """사용자 기본 정보(나이·성별)와 나이 기반 안전 심박 참고값을 반환.

    나이→추정 최대심박(220−나이)·중강도 목표심박대는 결정론적 안전 참고값이며,
    최종 강도 판단은 코치 LLM이 한다(coach.txt 원칙)."""
    session = get_session()
    try:
        user = session.query(User).filter_by(user_id=user_id).first()
    finally:
        session.close()
    if not user:
        return "정보 없음", ""
    parts = []
    if user.age:
        parts.append(f"나이 {user.age}세")
    if user.gender:
        parts.append(f"성별 {user.gender}")
    basics = ", ".join(parts) if parts else "정보 없음"
    hr = ""
    if user.age:
        hrmax = 220 - user.age
        lo, hi = round(hrmax * 0.5), round(hrmax * 0.7)
        hr = (f"추정 최대심박 약 {hrmax}bpm, 중강도 목표심박대 {lo}~{hi}bpm. "
              f"나이가 많거나 고혈압 등 심혈관 위험요인이 있으면 중강도 하단 이하로 보수적으로 설정.")
    return basics, hr


def _get_active_goals(user_id: str) -> str | None:
    """활성 장기 목표 + 최근 진행도를 코칭 컨텍스트용 텍스트로 반환."""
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
            parts = [f"[{g.goal_type}] {g.description}"]
            # 최근 진행 기록 (현재값은 baseline이 아니라 최신 측정값 기준)
            last = (
                session.query(GoalProgress)
                .filter_by(goal_id=g.id)
                .order_by(GoalProgress.recorded_at.desc())
                .first()
            )
            current = last.value if last else g.current_value
            if current is not None and g.target_value is not None and g.unit:
                diff = abs(current - g.target_value)
                parts.append(
                    f"현재={current}{g.unit}, 목표={g.target_value}{g.unit}, 차이={diff:.1f}{g.unit}"
                )
            elif current is not None and g.unit:
                parts.append(f"현재={current}{g.unit}")
            if g.target_date:
                parts.append(f"목표일={g.target_date}")
            if last:
                parts.append(f"마지막 기록={last.value}{g.unit or ''} ({last.recorded_at.strftime('%m-%d')})")
            lines.append(" | ".join(parts))
        return "\n".join(lines)
    finally:
        session.close()


def _save_plan(user_id: str, plan: dict):
    session = get_session()
    session.add(CoachingHistory(
        user_id=user_id,
        date=date.today(),
        plan_json=json.dumps(plan, ensure_ascii=False),
    ))
    session.commit()
    session.close()


def coach_agent_node(state: AgentState) -> dict:
    """일일 코칭 플랜 생성: 페르소나 + 최근 PGHD + 상담 피드백 → Ollama LLM.

    - daily_coaching 세션: 플랜을 토큰 스트리밍하고 메시지로 반환 (코치가 1차 에이전트).
    - counseling 세션(상담→코치 협업 핸드오프): 토큰을 스트리밍하지 않고
      coaching_updated 이벤트만 보낸다. 플랜 JSON은 채팅 history에 추가하지 않는다.
    """
    # 상담에서 그래프 엣지로 넘어온 핸드오프인지 판별
    is_handoff = state.get("session_type") == "counseling"
    system = _load_prompt()
    llm = _get_llm()

    persona = (
        state.get("persona_summary")
        or load_persona(state["user_id"])
        or "페르소나 정보 없음 — 온보딩을 먼저 진행해주세요."
    )
    pghd, level_hint = _get_recent_pghd(state["user_id"])
    feedback = state.get("counsel_feedback") or _get_recent_feedback(state["user_id"])
    prev_plan = _get_recent_plan(state["user_id"])
    diet_history, diet_avoid = _get_recent_diet_missions(state["user_id"])
    active_goals = _get_active_goals(state["user_id"])
    user_basics, hr_hint = _get_user_safety(state["user_id"])
    effectiveness = _coaching_effectiveness(state["user_id"])

    # 반복 도구 루프로 근거 수집 — 모델이 활동 강도·피드백을 보고 가이드라인을
    # (필요하면 여러 번) 검색하고, 야외 운동이 유의미하면 위치도 확인한다.
    # pghd는 이미 7일치를 직접 조회했고 실시간 sync 대기를 피하려 도구셋에서 제외.
    rag_seed = (
        "오늘 맞춤 운동 플랜을 짜기 위한 근거를 수집하세요.\n"
        f"활동 강도 참고: {level_hint}\n"
        f"상담 피드백: {feedback if feedback else '없음'}\n"
        + (f"장기 목표(이 목표 달성에 도움되는 운동 유형의 가이드라인을 우선 검색): {active_goals}\n"
           if active_goals else "")
        + "필요한 신체활동 가이드라인을 검색하고, 야외 운동을 고려하면 오늘 날씨(weather)와 최근 위치도 확인하세요."
    )
    rag_context = gather_react_context(
        state["user_id"],
        [{"role": "user", "content": rag_seed}],
        tool_names=("rag", "gps", "weather", "park"),
    )

    log.info("=" * 70)
    log.info("코칭 에이전트 실행 시작 — user_id=%s", state["user_id"])
    log.info("[사용자 기본 정보] %s | [심박 참고] %s", user_basics, hr_hint or "없음")
    log.info("[코칭 효과 자가평가] %s", effectiveness)
    log.info("[페르소나]\n%s", persona)
    log.info("[최근 7일 PGHD]\n%s", pghd)
    log.info("[활동 강도 힌트] %s", level_hint)
    log.info("[이전 코칭 플랜]\n%s", prev_plan)
    log.info("[최근 식습관 미션]\n%s\n[오늘 제외 카테고리] %s", diet_history, diet_avoid or "없음")
    log.info("[이전 상담 피드백]\n%s", feedback)
    log.info("[근거 수집 시드]\n%s", rag_seed)
    log.info("[수집된 근거(반복 도구 루프)]\n%s", rag_context or "없음")

    _today = date.today()
    _weekday = "월화수목금토일"[_today.weekday()]
    context = (
        f"[오늘 날짜] {_today.isoformat()} ({_weekday}요일) "
        f"— [일정 특이사항] 항목의 날짜가 오늘과 같은지 이 날짜로 판단\n\n"
        f"[사용자 기본 정보] {user_basics}\n"
        + (f"[연령 기반 안전 심박 참고] {hr_hint}\n" if hr_hint else "")
        + "\n"
        f"[사용자 페르소나]\n{persona}\n\n"
        f"[최근 7일 PGHD]\n{pghd}\n\n"
        f"[이전 코칭 플랜]\n{prev_plan}\n\n"
        f"[최근 식습관 미션 이력]\n{diet_history}\n\n"
        + (f"[오늘 피해야 할 식습관 카테고리] {', '.join(diet_avoid)}\n"
           f"※ 위 카테고리는 최근에 이미 사용했습니다. 오늘은 나머지 중에서 고르세요.\n\n"
           if diet_avoid else "")
        + f"[이전 상담 피드백]\n{feedback}\n\n"
        f"[코칭 효과 자가평가]\n{effectiveness}\n\n"
        f"[규칙 기반 활동 강도 참고 — 자율 판단 적용]\n{level_hint}\n"
        + (f"\n[장기 목표 현황]\n{active_goals}\n"
           f"※ 오늘 코칭 플랜을 이 목표에 맞게 조정하고, 플랜 마지막에 오늘의 목표 측정값을 "
           f"물어보는 짧은 진행도 체크 문구를 추가하세요." if active_goals else "")
        + (f"\n[신체활동 가이드라인 근거]\n{rag_context}" if rag_context else "")
    )

    messages = [
        ChatMessage(role=MessageRole.SYSTEM, content=system),
        ChatMessage(role=MessageRole.USER, content=context),
    ]
    try:
        chunks = llm.stream_chat(messages)
        raw = ""
        thinking = ""
        for chunk in chunks:
            td = chunk.additional_kwargs.get("thinking_delta")
            if td:
                thinking += td
            if chunk.delta:
                raw += chunk.delta
                if not is_handoff:        # 핸드오프 시 플랜 JSON을 채팅에 흘리지 않음
                    write_token(chunk.delta)
    except Exception as e:
        log.exception("Ollama 호출 실패: %s", e)
        trace_event("fallback", node="coach", stage="ollama_error", error=str(e))
        err = f"⚠️ Ollama 연결 실패: {e}\n\nOllama를 설치하고 `ollama pull {settings.ollama_model}` 을 실행해주세요."
        write_token(err)
        return {"messages": [{"role": "assistant", "content": err}]}

    if thinking:
        log.info("[모델 사고과정(CoT)]\n%s", thinking)
    log.info("[LLM 원본 출력]\n%s", raw)

    plan = _parse_plan_json(raw)
    if "raw" in plan:   # 결정론 복구 실패 → LLM에 JSON 수리 한 번 요청
        log.warning("[플랜 JSON 파싱 실패 → LLM 복구 시도]")
        trace_event("fallback", node="coach", stage="json_repair")
        plan = _repair_plan_json_with_llm(llm, raw)
    log.info("[파싱된 플랜]\n%s", json.dumps(plan, ensure_ascii=False, indent=2))
    _save_plan(state["user_id"], plan)

    plan_json = json.dumps(plan, ensure_ascii=False)
    if is_handoff:
        # 상담→코치 협업: 앱에 플랜 갱신만 알리고 채팅 history는 건드리지 않는다
        write_event({"type": "coaching_updated"})
        return {"coaching_plan": plan_json}

    return {
        "coaching_plan": plan_json,
        "messages": [{"role": "assistant", "content": plan_json}],
    }
