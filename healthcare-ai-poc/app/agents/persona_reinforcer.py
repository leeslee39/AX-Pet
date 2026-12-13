"""페르소나 강화 — 누적된 행동 데이터와 상담 패턴으로 성격 페르소나(8축)를 점진적으로 갱신한다.

설계 철학:
- 판단(어느 축을 어떻게 바꿀지)은 LLM이 한다. 코드는 근거 수집·저장·안전 가드만 담당.
- 사용자를 지속적으로 관찰하며 페르소나를 살아있는 문서로 유지한다.

주간 스케줄러(app/scheduler/triggers.py)가 전 유저에 대해 호출한다.
"""
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from llama_index.core.llms import ChatMessage, MessageRole
from app.llm import index_llm

from app.config import settings
from app.db.sql_store import (
    get_session, DailyStats, CoachingHistory, CounselingHistory,
    LongTermGoal, GoalProgress,
)
from app.rag.persona_store import (
    load_persona, save_persona, extract_section, split_body, rebuild_persona,
    HISTORY_HEADER, EXPLORATION_HEADER,
)

_PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "persona_reinforce.txt"

_LOG_DIR = Path(__file__).parent.parent.parent / "logs"
_LOG_DIR.mkdir(exist_ok=True)
log = logging.getLogger("persona_reinforce")
if not log.handlers:
    log.setLevel(logging.INFO)
    _handler = logging.FileHandler(_LOG_DIR / "persona_reinforce.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(_handler)
    log.propagate = False


def _get_llm():
    return index_llm(model=settings.ollama_model, temperature=settings.temp_synthesize)


# ── 근거 수집 ────────────────────────────────────────────────────────────────

def _pghd_summary(user_id: str, days: int = 21) -> str:
    """최근 PGHD를 평균·추세로 요약. 데이터 없으면 빈 문자열."""
    session = get_session()
    try:
        start = date.today() - timedelta(days=days)
        stats = (
            session.query(DailyStats)
            .filter(DailyStats.user_id == user_id, DailyStats.date >= start)
            .order_by(DailyStats.date)
            .all()
        )
    finally:
        session.close()
    if not stats:
        return ""

    def _avg(vals):
        vals = [v for v in vals if v is not None]
        return sum(vals) / len(vals) if vals else None

    steps = [s.step_count for s in stats]
    active = [s.active_minutes for s in stats]
    sleep = [s.sleep_hours for s in stats]

    lines = [f"최근 {days}일 중 {len(stats)}일 기록"]
    avg_steps, avg_active, avg_sleep = _avg(steps), _avg(active), _avg(sleep)
    if avg_steps is not None:
        lines.append(f"평균 걸음수 {avg_steps:.0f}")
    if avg_active is not None:
        lines.append(f"평균 활동 {avg_active:.0f}분")
    if avg_sleep is not None:
        lines.append(f"평균 수면 {avg_sleep:.1f}h")

    # 전반부 vs 후반부 활동량 추세 (충분한 일수가 있을 때만)
    if len(active) >= 4:
        mid = len(active) // 2
        first = _avg(active[:mid])
        second = _avg(active[mid:])
        if first is not None and second is not None and first > 0:
            delta = (second - first) / first * 100
            if abs(delta) >= 15:
                trend = "증가" if delta > 0 else "감소"
                lines.append(f"활동량 후반부 {trend} 추세({delta:+.0f}%)")
    return ", ".join(lines)


def _adherence_summary(user_id: str, days: int = 28) -> str:
    """최근 코칭 플랜의 이행률(앱에서 완료 표시한 비율). 행동-의지 간극의 핵심 근거."""
    session = get_session()
    try:
        start = date.today() - timedelta(days=days)
        plans = (
            session.query(CoachingHistory)
            .filter(CoachingHistory.user_id == user_id, CoachingHistory.date >= start)
            .all()
        )
    finally:
        session.close()
    if not plans:
        return ""
    total = len(plans)
    done = sum(1 for p in plans if p.completion_status == "done")
    pct = done / total * 100
    return f"최근 {days}일 코칭 {total}건 중 {done}건 이행(이행률 {pct:.0f}%)"


def _goal_trend_summary(user_id: str) -> str:
    """활성 장기 목표의 진행 추세 요약."""
    session = get_session()
    try:
        goal = (
            session.query(LongTermGoal)
            .filter_by(user_id=user_id, status="active")
            .order_by(LongTermGoal.created_at.desc())
            .first()
        )
        if not goal:
            return ""
        progress = (
            session.query(GoalProgress)
            .filter_by(goal_id=goal.id)
            .order_by(GoalProgress.recorded_at)
            .all()
        )
    finally:
        session.close()
    u = goal.unit or ""
    head = f"'{goal.description}' 목표"
    if goal.target_value is not None:
        head += f"(목표 {goal.target_value}{u})"
    if not progress:
        return head + " — 진행 기록 없음"
    seq = " → ".join(f"{p.value}{u}" for p in progress[-5:])
    return f"{head} — 진행 {seq} (기록 {len(progress)}건)"


def _counseling_pattern_summary(user_id: str, limit: int = 8) -> str:
    """최근 상담의 빈도·발화·만족도 — 상담 패턴(반복 주제·정서 톤) 파악용."""
    session = get_session()
    try:
        records = (
            session.query(CounselingHistory)
            .filter_by(user_id=user_id)
            .order_by(CounselingHistory.timestamp.desc())
            .limit(limit)
            .all()
        )
    finally:
        session.close()
    if not records:
        return ""
    records = list(reversed(records))  # 시간순
    span = ""
    if records[0].timestamp and records[-1].timestamp:
        span = f"{records[0].timestamp.strftime('%m-%d')}~{records[-1].timestamp.strftime('%m-%d')}"
    lines = [f"최근 상담 {len(records)}회{(' (' + span + ')') if span else ''}"]
    for r in records:
        msg = (r.message or "").strip().replace("\n", " ")
        if len(msg) > 120:
            msg = msg[:120] + "…"
        rating = f" [만족도 {r.rating}★]" if r.rating else ""
        when = r.timestamp.strftime("%m-%d") if r.timestamp else "?"
        lines.append(f"- {when}{rating}: {msg}")
    return "\n".join(lines)


# ── 8축 파싱·병합 / 결정론적 이벤트 로그 재구성 ───────────────────────────────
# LLM은 "바뀐 축"만 판단하고, 변하지 않은 축·부상·일정 보존은 코드가 보장한다.

_AXIS_LABELS = [
    "동기 유형", "행동 패턴", "사회적 성향", "스트레스 대처", "자기 인식 장벽",
    "목표 스타일", "직업 및 생활패턴", "건강 상태", "디지털 활용", "코칭 접근법 권장", "특이사항",
]
_EVENT_START = re.compile(r'(?m)^\s*(?:\[부상|\[건강|\[일정|\[상담 업데이트|\[일반상담 업데이트|페르소나_변경|코칭_재생성)')


def _field(line: str, name: str) -> str:
    m = re.search(rf'{name}:\s*([^,\n\]]+)', line)
    return m.group(1).strip() if m else ""


def _label(line: str) -> str:
    return _field(line, "부위")


def _split_head_tail(persona: str) -> tuple[str, str]:
    """8축 블록(head)과 이벤트 로그(tail)를 분리."""
    m = _EVENT_START.search(persona)
    if m:
        return persona[:m.start()], persona[m.start():]
    return persona, ""


def _parse_axes(text: str) -> dict[str, str]:
    """'라벨: 값' 형식 줄을 {라벨: 값}으로 파싱 (8축 라벨만 인식)."""
    axes: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        for lbl in _AXIS_LABELS:
            if line.startswith(lbl + ":"):
                axes[lbl] = line[len(lbl) + 1:].strip()
                break
    return axes


def _active_injury_lines(persona: str) -> list[str]:
    """[부상 기록]만 있고 대응되는 [부상 완치]가 없는 미해결 부상의 원본 기록 라인."""
    records: dict[str, str] = {}
    healed: set[str] = set()
    for line in persona.splitlines():
        if "[부상 기록" in line:
            part = _label(line)
            if part:
                records[part] = line.strip()
        elif "[부상 완치" in line:
            part = _label(line)
            if part:
                healed.add(part)
    return [l for p, l in records.items() if p not in healed]


def _active_health_lines(persona: str) -> list[str]:
    """[건강 상태]로 기록됐고 [건강 호전]으로 해소되지 않은 건강 상태의 원본 기록 라인.

    안전 정보라 강화 과정에서 유실되지 않도록 결정론적으로 보존한다(부상과 동일 원칙)."""
    records: dict[str, str] = {}
    resolved: set[str] = set()
    for line in persona.splitlines():
        if "[건강 상태" in line:
            k = _field(line, "항목")
            if k:
                records[k] = line.strip()
        elif "[건강 호전" in line:
            k = _field(line, "항목")
            if k:
                resolved.add(k)
    return [l for k, l in records.items() if k not in resolved]


def _extract_history(persona: str) -> list[str]:
    """페르소나에 누적된 [변경 이력] 섹션의 항목 줄('- …')을 추출."""
    idx = persona.find(HISTORY_HEADER)
    if idx == -1:
        return []
    block = persona[idx + len(HISTORY_HEADER):]
    return [ln.strip() for ln in block.splitlines() if ln.strip().startswith("- ")]


def _future_schedule_lines(persona: str) -> list[str]:
    """오늘 이후 날짜의 [일정 특이사항]만 보존 (지난 일회성 일정은 제거)."""
    today = date.today()
    out: list[str] = []
    seen: set[str] = set()
    for line in persona.splitlines():
        m = re.search(r'\[일정 특이사항 (\d{4}-\d{2}-\d{2})\]', line)
        if not m:
            continue
        try:
            d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if d >= today:
            clean = line[line.index("[일정"):].strip()
            if clean not in seen:
                seen.add(clean)
                out.append(clean)
    return out


# ── 강화 본체 ────────────────────────────────────────────────────────────────

def reinforce_persona(user_id: str) -> bool:
    """누적 행동·상담 근거로 페르소나를 점진적으로 갱신. 갱신 시 True, 건너뛰면 False."""
    persona = load_persona(user_id)
    if not persona:
        log.info("[skip] user=%s — 페르소나 없음", user_id)
        return False

    pghd = _pghd_summary(user_id)
    adherence = _adherence_summary(user_id)
    goal = _goal_trend_summary(user_id)
    counseling = _counseling_pattern_summary(user_id)

    # 근거가 하나도 없으면 갱신할 게 없다 — 보수적으로 건너뜀.
    if not any([pghd, adherence, goal, counseling]):
        log.info("[skip] user=%s — 행동·상담 근거 없음", user_id)
        return False

    head, _ = _split_head_tail(persona)
    axes = _parse_axes(head)
    if not axes:
        # 표준 8축 형식이 아니면 안전하게 건너뜀(원본 보호) — 잘못 재구성하지 않는다.
        log.warning("[skip] user=%s — 8축 형식 파싱 실패, 원본 유지", user_id)
        return False

    today = date.today().isoformat()
    evidence = (
        f"[오늘 날짜] {today}\n\n"
        f"[현재 페르소나]\n{persona}\n\n"
        f"[최근 행동 데이터(PGHD)]\n{pghd or '없음'}\n\n"
        f"[코칭 이행률]\n{adherence or '없음'}\n\n"
        f"[장기 목표 진행]\n{goal or '없음'}\n\n"
        f"[상담 패턴]\n{counseling or '없음'}"
    )

    system = _PROMPT_PATH.read_text(encoding="utf-8")
    try:
        resp = _get_llm().chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=evidence),
        ])
        out = (resp.message.content or "").strip()
    except Exception as e:
        log.warning("[fail] user=%s — LLM 호출 실패: %s", user_id, e)
        return False

    # 변경된 축만 파싱해 원본 축 위에 병합 — 근거 없는 축은 원본 그대로 보존(드리프트 차단).
    updates = {k: v for k, v in _parse_axes(out).items() if v}
    changed = {k: v for k, v in updates.items() if axes.get(k) != v}
    if not changed:
        log.info("[no-change] user=%s — 갱신할 축 없음 (out=%r)", user_id, out[:80])
        return False

    # 갱신 전 값(before)으로 변경 이력 라인을 만든 뒤 병합한다.
    new_history = [
        f"- {today} {k}: {axes.get(k)} → {v}" for k, v in changed.items()
    ]
    axes.update(changed)

    # 결정론적 재구성: 정규 순서의 11축 + (미래 일정 + 미해결 부상/건강) + [탐색 목표] + [변경 이력].
    # 부상·일정·건강·탐색목표는 코드가 보존하고, 변경 이력은 누적(컴팩트 때 오래된 것부터 잘림).
    axis_block = "\n".join(f"{lbl}: {axes[lbl]}" for lbl in _AXIS_LABELS if lbl in axes)
    tail_lines = (
        _future_schedule_lines(persona)
        + _active_injury_lines(persona)
        + _active_health_lines(persona)
    )
    body = axis_block + ("\n\n" + "\n".join(tail_lines) if tail_lines else "")
    exploration = extract_section(persona, EXPLORATION_HEADER)        # 탐색 목표 보존
    history = extract_section(persona, HISTORY_HEADER) + new_history
    new_persona = rebuild_persona(body, exploration, history)

    save_persona(user_id, new_persona)
    log.info("[ok] user=%s 강화 완료 — 변경 축: %s\n--- 근거 ---\n%s\n--- before ---\n%s\n--- after ---\n%s",
             user_id, list(changed), evidence, persona, new_persona)
    return True


def generate_exploration_goals(user_id: str) -> bool:
    """메타 자율성: 사용자를 더 알기 위한 '탐색 목표'를 LLM이 스스로 세워 페르소나 [탐색 목표] 섹션에 둔다.

    확신도 낮은 축뿐 아니라 코칭에 도움될 깊은 정보(성공 맥락·진짜 동기 등)까지 포함. 강화 주기마다
    재생성되어, 이미 알게 된 목표는 자연히 빠지고 새 목표로 교체된다. 상담이 이 목표를 능동 추구한다."""
    persona = load_persona(user_id)
    if not persona:
        return False
    counseling = _counseling_pattern_summary(user_id)
    system = (_PROMPT_PATH.parent / "explore_goals.txt").read_text(encoding="utf-8")
    user = f"[현재 페르소나]\n{split_body(persona)}\n\n[최근 상담 패턴]\n{counseling or '없음'}"
    try:
        out = (_get_llm().chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=user),
        ]).message.content or "").strip()
    except Exception as e:
        log.warning("[explore-fail] user=%s — %s", user_id, e)
        return False

    goals: list[str] = []
    for ln in out.splitlines():
        s = ln.strip()
        if not s or s == "없음" or s.startswith("["):
            continue
        if not s.startswith("- "):
            s = "- " + s.lstrip("•*-0123456789. ").strip()
        goals.append(s)
    goals = goals[:3]

    body = split_body(persona)
    history = extract_section(persona, HISTORY_HEADER)
    new_persona = rebuild_persona(body, goals, history)
    if new_persona != persona:
        save_persona(user_id, new_persona)
    log.info("[explore] user=%s — 탐색 목표 %d개: %s", user_id, len(goals), goals)
    return True
