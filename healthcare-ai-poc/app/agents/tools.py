"""상담 에이전트 부수효과(side-effect) 도구 정의 + 디스패처.

기존 마커(`페르소나_변경:`, `코칭_재생성:`, `강도_조정:` 등) 기반 처리를
Ollama function-calling으로 전환한다.

- 추출 패스: LLM에게 도구 목록을 주고 tool_calls만 받아온다 (스트리밍 X).
- 디스패처: tool_calls를 결정론적으로 해석해 Effects로 변환한다 (순수 함수).
  실제 부수효과(페르소나 저장·코칭 재생성)는 호출부(counsel_agent)가 수행한다.

페르소나에 기록하는 라인은 기존 마커 포맷과 동일하게 작성하여
_extract_injury_lines 등 기존 파싱 로직과 호환된다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.config import settings
from app.llm import raw_tool_call, raw_text

_PROMPT_DIR = Path(__file__).parent.parent / "prompts"


# ── 도구 스키마 (Ollama /api/chat tools 형식) ──────────────────────────────

def _tool(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


_RECORD_FACT = _tool(
    "record_personal_fact",
    "사용자에 관한 새로운 사실을 알게 되면 호출. 직접 말한 것뿐 아니라 대화에서 "
    "추론되는 사실도 포함(예: '안양천에서 뛰었어'→안양 인근 생활). "
    "예: 거주지·퇴근 시간·식습관·신체 조건·선호도·가족·근무 패턴. 부상/일정/운동변경 요청은 제외.",
    {"fact": {"type": "string", "description": "기록할 사실 한 줄 (예: '저녁 8시에 퇴근함')"}},
    ["fact"],
)

_RECORD_INJURY = _tool(
    "record_injury",
    "사용자가 새로운 부상·통증·신체 이상을 언급하면 호출 (예: 다쳤어, 삐었어, 무릎이 아파).",
    {
        "body_part": {"type": "string", "description": "부상 부위 (예: 무릎, 어깨)"},
        "symptom": {"type": "string", "description": "증상 설명"},
    },
    ["body_part"],
)

_UPDATE_INJURY = _tool(
    "update_injury_status",
    "기존 부상의 회복 상태를 확인했을 때 호출. status는 호전/유지/악화 중 하나.\n"
    "- 호전: 조금이라도 나아졌다는 표현 — '나아졌어요', '좀 나아졌어요', '많이 나아졌어요', "
    "'좋아지고 있어요', '괜찮아지는 중'. (완치가 아니라 회복 중인 모든 경우)\n"
    "- 유지: '비슷해요', '그대로예요', '똑같아요'.\n"
    "- 악화: '더 아파요', '안 좋아졌어요', '심해졌어요'.",
    {
        "body_part": {"type": "string"},
        "status": {"type": "string", "enum": ["호전", "유지", "악화"]},
    },
    ["body_part", "status"],
)

_HEAL_INJURY = _tool(
    "mark_injury_healed",
    "부상이 **완전히** 나았다고 명시적으로 말할 때만 호출. "
    "예: '이제 안 아파요', '다 나았어요', '완전히 나았어요', '이제 괜찮아요(통증 없음)'.\n"
    "⚠️ '좀 나아졌어요', '많이 나아졌어요', '나아지고 있어요' 같은 **부분적 호전은 절대 호출 금지** "
    "— 이 경우 update_injury_status를 status='호전'으로 호출하세요.",
    {"body_part": {"type": "string"}},
    ["body_part"],
)

_RECORD_HEALTH = _tool(
    "record_health_condition",
    "사용자가 지속적인 건강 상태·만성 질환·의학적 소견을 언급하면 호출 "
    "(예: '고혈압 전단계 진단받았어요', '당뇨가 있어요', '체력이 많이 떨어졌어요'). "
    "⚠️ 일시적 통증·부상은 record_injury를 사용하세요.",
    {
        "condition": {"type": "string", "description": "건강 상태/질환명 (예: 고혈압 전단계)"},
        "detail": {"type": "string", "description": "부연 설명 (선택)"},
    },
    ["condition"],
)

_RESOLVE_HEALTH = _tool(
    "resolve_health_condition",
    "기록된 건강 상태가 해소·정상화됐다고 명시하면 호출 (예: '혈압이 정상으로 돌아왔어요').",
    {"condition": {"type": "string"}},
    ["condition"],
)

_RECORD_SCHEDULE = _tool(
    "record_future_schedule",
    "운동에 영향을 줄 향후 일정을 언급하면 호출 (예: 내일 회식, 다음 주 출장, 금요일 병원).",
    {
        "date_expr": {"type": "string", "description": "원문 날짜 표현 (예: '내일', '다음 주 화요일')"},
        "note": {"type": "string", "description": "일정 내용 (예: '회식으로 운동 어려움')"},
    },
    ["date_expr", "note"],
)

_ADJUST_COACHING = _tool(
    "adjust_today_coaching",
    "사용자가 오늘 운동을 직접 바꿔달라고 명시적으로 요청하면 호출 "
    "(예: 강도 낮춰줘, 짧게 해줘, 다른 운동으로 바꿔줘, XXX 넣어줘).",
    {"reason": {"type": "string", "description": "조정 이유 (사용자 요청 내용)"}},
    ["reason"],
)

_SET_INTENSITY = _tool(
    "set_intensity_adjustment",
    "마무리 상담에서 오늘 운동 강도 피드백을 다음날 코칭에 반영할 때 호출. "
    "너무 힘들었으면 하향, 너무 쉬웠으면 상향, 적당했으면 유지.",
    {"direction": {"type": "string", "enum": ["상향", "하향", "유지"]}},
    ["direction"],
)

_ADD_COACH_NOTE = _tool(
    "add_coach_note",
    "내일 코칭에 반영할 특이사항을 코치에게 전달할 때 호출 "
    "(예: 사용자가 유산소 중심을 원함, 바쁜 한 주 예정). 사용자 요청은 'note'에 그대로 담는다.",
    {"note": {"type": "string"}},
    ["note"],
)

_SET_LONG_TERM_GOAL = _tool(
    "set_long_term_goal",
    "사용자가 장기 목표(다이어트, 근육 증가, 체력 향상 등)를 표현하면 호출. "
    "대화에서 파악된 정보만 채우고, 모르는 필드는 생략하세요.",
    {
        "goal_type": {
            "type": "string",
            "enum": ["weight_loss", "muscle_gain", "endurance", "custom"],
            "description": "목표 유형: weight_loss(감량), muscle_gain(근육), endurance(체력), custom(기타)",
        },
        "description": {"type": "string", "description": "사용자 원문 목표 요약"},
        "target_value": {"type": "number", "description": "목표 수치 (예: 목표 체중 65)"},
        "current_value": {"type": "number", "description": "현재 수치 (예: 현재 체중 75)"},
        "unit": {"type": "string", "description": "단위 (예: kg, %, 분)"},
        "target_date": {"type": "string", "description": "목표 달성 희망 날짜 YYYY-MM-DD"},
    },
    ["goal_type", "description"],
)

_RECORD_GOAL_PROGRESS = _tool(
    "record_goal_progress",
    "사용자가 장기 목표와 관련된 오늘의 측정값을 알려줄 때 호출 "
    "(예: '오늘 몸무게 72kg이에요', '체지방 25%예요').",
    {
        "goal_type": {
            "type": "string",
            "enum": ["weight_loss", "muscle_gain", "endurance", "custom"],
        },
        "value": {"type": "number", "description": "오늘 측정값"},
        "unit": {"type": "string", "description": "단위"},
        "note": {"type": "string", "description": "추가 메모 (선택)"},
    },
    ["goal_type", "value"],
)


# 일반 상담 모드에서 제공하는 도구
GENERAL_TOOLS = [
    _RECORD_FACT, _RECORD_INJURY, _UPDATE_INJURY,
    _HEAL_INJURY, _RECORD_HEALTH, _RESOLVE_HEALTH,
    _RECORD_SCHEDULE, _ADJUST_COACHING,
    _SET_LONG_TERM_GOAL, _RECORD_GOAL_PROGRESS,
]

# 구조화 마무리 상담에서 제공하는 도구
# (코치가 플랜 끝에 목표 측정값을 물어보므로 진행도 기록 도구를 포함한다)
FINALE_TOOLS = [
    _SET_INTENSITY, _ADD_COACH_NOTE, _RECORD_FACT,
    _RECORD_INJURY, _UPDATE_INJURY, _HEAL_INJURY,
    _RECORD_HEALTH, _RESOLVE_HEALTH, _RECORD_SCHEDULE,
    _RECORD_GOAL_PROGRESS,
]

_EXTRACT_SYSTEM = (
    "당신은 운동 상담 대화를 분석해 후속 처리가 필요한 항목을 도구 호출로 보고하는 분석기입니다.\n"
    "- 대화 내용에 해당하는 도구만 호출하세요. 해당 항목이 없으면 아무 도구도 호출하지 마세요.\n"
    "- 사용자에게 보낼 텍스트는 작성하지 마세요. 도구 호출만 출력합니다.\n"
    "- 단순한 감정 표현·잡담·질문에는 도구를 호출하지 않습니다.\n"
    "\n"
    "[새로운 사실 추론 — 중요]\n"
    "사용자가 '나 X야'처럼 직접 말하지 않아도, 대화에서 드러나는 새 사실을 추론해 record_personal_fact로 기록하세요.\n"
    "거주지·생활권, 가족 구성, 직업·근무 패턴, 생활 습관, 신체·환경 조건 등이 대상입니다.\n"
    "예) '안양천에서 뛰었어' → '안양천 인근에서 운동/생활', '애 유치원 보내고' → '미취학 자녀 양육 중',\n"
    "    '11시에야 집에 와' → '야근 잦아 늦게 귀가'.\n"
    "단, 대화로 뒷받침되는 것만 기록하고 과한 추측은 하지 마세요. 이미 알려진 사실과 중복되면 호출하지 않습니다.\n"
    "또한 '오늘 ~함'·'~할 예정' 같은 일회성·당일 한정 사건은 record_personal_fact로 기록하지 마세요"
    "(향후 일정은 record_future_schedule, 단순 당일 사건은 무시). 지속되는 특성·패턴만 사실로 남깁니다."
)


# ── 추출 패스 ──────────────────────────────────────────────────────────────

def extract_tool_calls(messages: list[dict], tools: list[dict], context: str = "") -> list[dict]:
    """대화를 분석해 호출된 도구 목록을 반환. 실패 시 빈 리스트.

    반환 형식: [{"name": str, "arguments": dict}, ...]
    """
    sys_content = _EXTRACT_SYSTEM + (f"\n\n[참고 컨텍스트]\n{context}" if context else "")
    payload_msgs = [{"role": "system", "content": sys_content}]
    for m in messages:
        role = "user" if m["role"] == "user" else "assistant"
        payload_msgs.append({"role": role, "content": m["content"]})

    # 경량 분류 작업 — 백엔드(ollama question_model | vllm)에 위임
    return raw_tool_call(payload_msgs, tools, temperature=0.1)


def filter_new_facts(persona: str, lines: list[str]) -> list[str]:
    """페르소나에 반영할 라인 중, 자유텍스트 사실은 중복 전담 4b로 신규성만 검사해 거른다.

    - [부상/건강/일정 …] 같은 구조화 이벤트 라인은 검사 없이 그대로 통과(안전·결정론).
    - 자유텍스트 사실은 e4b 분류기에 (기존 페르소나, 새 사실)을 주고 '중복/신규'을 판정,
      '중복'으로 확실히 판정된 것만 버린다(애매·실패 시 보존 — 정보 손실 방지).
    """
    if not lines:
        return []
    try:
        system = (_PROMPT_DIR / "fact_dedup.txt").read_text(encoding="utf-8")
    except Exception:
        return lines  # 프롬프트 없으면 게이트 비활성(보존)

    kept: list[str] = []
    for line in lines:
        if not line or line.startswith("["):   # 구조화 이벤트는 그대로
            kept.append(line)
            continue
        user = f"[기존 페르소나]\n{persona or '없음'}\n\n[새 사실]\n{line}"
        verdict = raw_text([
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ], temperature=0)   # 실패 시 "" → 보존
        # '중복'이 명시될 때만 버림. 그 외(신규·애매·빈 응답)는 보존.
        if "중복" in verdict and "신규" not in verdict:
            continue
        kept.append(line)
    return kept


# ── 디스패처 (순수 변환) ────────────────────────────────────────────────────

@dataclass
class GoalData:
    """set_long_term_goal / record_goal_progress 도구 호출 결과."""
    goal_type: str = ""
    description: str = ""
    target_value: float | None = None
    current_value: float | None = None
    unit: str | None = None
    target_date: str | None = None   # YYYY-MM-DD
    # 진행도 기록 필드
    progress_value: float | None = None
    progress_note: str | None = None

    def is_new_goal(self) -> bool:
        return bool(self.goal_type and self.description)

    def is_progress(self) -> bool:
        return self.progress_value is not None

    def missing_fields(self) -> list[str]:
        """목표 구체화에 필요하지만 아직 없는 필드 목록."""
        missing = []
        if self.current_value is None:
            missing.append("current_value")
        if self.target_value is None:
            missing.append("target_value")
        if self.target_date is None:
            missing.append("target_date")
        return missing


@dataclass
class Effects:
    """tool_calls 해석 결과. 실제 저장/재생성은 호출부가 수행한다."""
    persona_lines: list[str] = field(default_factory=list)   # 페르소나에 append할 라인
    retrigger_reason: str | None = None                      # 코칭 재생성 사유 (있으면 재생성)
    intensity: str | None = None                             # 강도_조정 (상향/하향/유지)
    coach_notes: list[str] = field(default_factory=list)     # 코치 특이사항
    goal: GoalData | None = None                             # 장기 목표 데이터

    def has_persona_change(self) -> bool:
        return bool(self.persona_lines)

    def build_feedback(self) -> str | None:
        """코치 에이전트용 피드백 텍스트 조립 (기존 강도_조정/특이사항 포맷)."""
        if not self.intensity and not self.coach_notes:
            return None
        parts = []
        if self.intensity:
            parts.append(f"강도_조정: {self.intensity}")
        if self.coach_notes:
            parts.append("특이사항: " + "; ".join(self.coach_notes))
        return "\n".join(parts)


def apply_tool_calls(tool_calls: list[dict], resolve_date) -> Effects:
    """tool_calls를 Effects로 변환. resolve_date: 상대 날짜→YYYY-MM-DD 변환 함수."""
    eff = Effects()
    today = date.today().isoformat()

    for call in tool_calls:
        name = call["name"]
        args = call["arguments"]

        if name == "record_personal_fact":
            fact = (args.get("fact") or "").strip()
            if fact:
                eff.persona_lines.append(fact)

        elif name == "record_injury":
            part = (args.get("body_part") or "").strip()
            symptom = (args.get("symptom") or "").strip()
            if part:
                line = f"[부상 기록 {today}] 부위: {part}"
                if symptom:
                    line += f", 증상: {symptom}"
                eff.persona_lines.append(line)
                eff.retrigger_reason = f"{part} 부상으로 인한 해당 부위 운동 제외 및 루틴 변경"

        elif name == "update_injury_status":
            part = (args.get("body_part") or "").strip()
            status = (args.get("status") or "").strip()
            if part and status:
                eff.persona_lines.append(f"[부상 회복 확인 {today}] 부위: {part}, 상태: {status}")
                if status == "악화":
                    eff.retrigger_reason = f"{part} 부상 악화로 인한 루틴 재조정"

        elif name == "mark_injury_healed":
            part = (args.get("body_part") or "").strip()
            if part:
                eff.persona_lines.append(f"[부상 완치 {today}] 부위: {part}")

        elif name == "record_health_condition":
            cond = (args.get("condition") or "").strip()
            detail = (args.get("detail") or "").strip()
            if cond:
                line = f"[건강 상태 {today}] 항목: {cond}"
                if detail:
                    line += f", 내용: {detail}"
                eff.persona_lines.append(line)
                eff.coach_notes.append(f"건강 상태: {cond} — 운동 강도·유형 안전 조정 필요")
                if not eff.retrigger_reason:
                    eff.retrigger_reason = f"{cond} 건강 상태 반영한 루틴 안전 조정"

        elif name == "resolve_health_condition":
            cond = (args.get("condition") or "").strip()
            if cond:
                eff.persona_lines.append(f"[건강 호전 {today}] 항목: {cond}")

        elif name == "record_future_schedule":
            date_expr = (args.get("date_expr") or "").strip()
            note = (args.get("note") or "").strip()
            resolved = resolve_date(date_expr) if date_expr else today
            # resolve_date는 텍스트 치환기이므로 표현이 그대로 남을 수 있음 → 날짜만 추출 시도
            iso = _first_iso_date(resolved)
            if note:
                if iso:
                    eff.persona_lines.append(f"[일정 특이사항 {iso}] {note}")
                elif date_expr:
                    # 날짜 해석 실패 → 오늘로 오기록하지 않고 원문 표현 보존(다음 강화 때 정리)
                    eff.persona_lines.append(f"[일정 특이사항 미정] {note} (원문: {date_expr})")
                else:
                    eff.persona_lines.append(f"[일정 특이사항 {today}] {note}")

        elif name == "adjust_today_coaching":
            reason = (args.get("reason") or "").strip()
            if reason:
                eff.retrigger_reason = f"사용자_요청: {reason}"
                eff.coach_notes.append(f"사용자_요청: {reason}")

        elif name == "set_intensity_adjustment":
            direction = (args.get("direction") or "").strip()
            if direction in ("상향", "하향", "유지"):
                eff.intensity = direction

        elif name == "add_coach_note":
            note = (args.get("note") or "").strip()
            if note:
                eff.coach_notes.append(note)

        elif name == "set_long_term_goal":
            # e4b가 target_date를 ISO로 못 주고 상대표현('3개월 후')·'M월 D일'을 줄 수 있다.
            # 일정 처리와 동일하게 리졸버로 정규화한다(실패 시 None 유지 — 오늘로 강제하지 않음).
            raw_date = (args.get("target_date") or "").strip()
            iso_date = None
            if raw_date:
                iso_date = _first_iso_date(raw_date) or _first_iso_date(resolve_date(raw_date))
            g = GoalData(
                goal_type=args.get("goal_type", ""),
                description=args.get("description", ""),
                target_value=args.get("target_value"),
                current_value=args.get("current_value"),
                unit=args.get("unit"),
                target_date=iso_date,
            )
            # 신규 목표(설명 포함)거나, 기존 목표를 보강하는 후속 답변(수치·날짜만)이면 반영.
            if g.goal_type and (g.description or g.target_value is not None
                                or g.current_value is not None or g.target_date):
                eff.goal = g

        elif name == "record_goal_progress":
            if eff.goal is None:
                eff.goal = GoalData(goal_type=args.get("goal_type", ""))
            eff.goal.progress_value = args.get("value")
            eff.goal.progress_note = args.get("note")
            eff.goal.unit = eff.goal.unit or args.get("unit")

    return eff


import re as _re

_ISO_RE = _re.compile(r"\d{4}-\d{2}-\d{2}")


def _first_iso_date(text: str) -> str | None:
    m = _ISO_RE.search(text or "")
    return m.group(0) if m else None
