import json
import logging
import re
from pathlib import Path
from llama_index.core.llms import ChatMessage, MessageRole
from app.llm import index_llm
from app.config import settings
from app.rag.persona_store import save_persona
from app.utils.streaming import write_token, write_event
from .state import (
    PersonaAgentState, REQUIRED_FIELDS,
    BASE_QUESTIONS, FOLLOWUP_DONE_MARKER,
)

# 필드별 답변 패턴 → 짧은 반응 (LLM 없이 자연스러운 대화 흐름 유지)
_FIELD_REACTIONS: dict[str, list[tuple[list[str], str]]] = {
    "motivation_trigger": [
        (["살", "다이어트", "체중", "뚱", "쪄"],  "외모 변화를 느낄 때 동기가 생기는군요."),
        (["건강", "병", "아프", "검진", "숨"],     "건강 신호를 받을 때 움직이게 되는군요."),
        (["스트레스", "답답", "짜증", "힘들"],     "스트레스가 쌓일 때 뭔가 해야겠다는 생각이 드는군요."),
        (["체력", "지쳐", "힘없", "계단"],        "체력의 한계를 느낄 때 동기가 생기는군요."),
        (["없", "별로", "모르", "그냥"],           "아직 구체적인 계기를 찾는 중이시군요."),
    ],
    "consistency_type": [
        (["흐지부지", "못 했", "끊었", "안 갔", "그만뒀", "작심삼일", "등록만"], "흐지부지된 경험이 있으시군요."),
        (["없어요", "꾸준히", "계속", "잘 해", "지금도"],                        "꾸준히 이어가신 경험이 있으시군요!"),
        (["한 번", "해봤", "잠깐", "조금"],                                       "짧게나마 시도해보신 경험이 있으시군요."),
    ],
    "social_preference": [
        (["혼자", "혼자서", "독립", "방해", "혼자가"],   "혼자 집중하는 게 더 편하시군요."),
        (["같이", "친구", "함께", "그룹", "파트너"],     "함께할 때 더 잘 되는 타입이시군요."),
        (["상관없", "둘 다", "상황", "아무나"],          "유연하게 맞춰가시는 편이군요."),
    ],
    "stress_coping": [
        (["먹", "음식", "치킨", "야식", "뭔가 먹"], "먹는 걸로 위로받는 편이시군요."),
        (["자", "수면", "잠", "눕", "쉬어"],        "쉬면서 회복하시는 타입이군요."),
        (["게임", "유튜브", "폰", "영상", "넷플"],   "디지털로 머리를 비우시는군요."),
        (["산책", "운동", "걷", "달리", "나가"],     "몸을 움직여서 푸시는군요!"),
        (["사람", "대화", "친구", "수다", "만나"],   "사람들과 어울리며 푸시는군요."),
        (["술", "음주", "한 잔"],                    "한 잔으로 푸시는 편이군요."),
    ],
    "self_barrier": [
        (["귀찮", "게을", "나태", "의지", "내일"],   "귀찮음과 미루기가 주된 패턴이군요."),
        (["시간", "바빠", "바쁜", "여유", "피곤"],   "시간이나 체력이 부족하다고 느끼시는군요."),
        (["모르", "방법", "뭘", "어떻게", "뭐부터"], "뭘 해야 할지 몰라 시작이 어려운 거군요."),
        (["혼자", "외로", "같이 할", "아무도"],      "함께할 사람이 없어서 힘드신 거군요."),
        (["돈", "비용", "비싸", "헬스장"],           "비용 부담이 걸림돌이 되는군요."),
    ],
    "goal_style": [
        (["짜", "계획", "예약", "정해", "루틴", "다 만들", "미리"],  "계획 세우는 걸 좋아하시는군요."),
        (["즉흥", "그냥", "자유", "현지", "되는대로", "가서 봐"],    "즉흥적으로 흘러가는 게 편하신군요."),
        (["반반", "둘 다", "상황", "중간"],                          "상황에 따라 다르게 하시는군요."),
    ],
}

_DEFAULT_REACTIONS = ["알겠어요.", "고마워요.", "참고할게요!", "좋아요."]


def _get_reaction(messages: list, prev_field: str | None) -> str:
    if not prev_field:
        return ""
    user_msgs = [m for m in messages if m["role"] == "user"]
    if not user_msgs:
        return ""
    last = user_msgs[-1]["content"]
    for keywords, reaction in _FIELD_REACTIONS.get(prev_field, []):
        if any(k in last for k in keywords):
            return reaction + " "
    idx = len(messages) % len(_DEFAULT_REACTIONS)
    return _DEFAULT_REACTIONS[idx] + " "

_PROMPTS = Path(__file__).parent.parent.parent / "prompts"

# ── 중복 질문 막기 ─────────────────────────────────────────────────────────────
# 글자 2개씩 묶음(bigram)의 겹침 비율. 띄어쓰기·문장부호·앞에 붙은 반응 문구에 흔들리지 않게
# 작은 쪽 기준(overlap coefficient)으로 잰다. 실제 로그에서 같은 질문은 0.7~0.9, 다른 질문은 0.15 이하.
DUP_THRESHOLD = 0.5


def _bigrams(text: str) -> set[str]:
    s = re.sub(r"[^가-힣a-zA-Z0-9]", "", text)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def question_similarity(a: str, b: str) -> float:
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / min(len(A), len(B))


def _asked_questions(messages: list) -> list[str]:
    return [m["content"] for m in messages if m["role"] == "assistant"]


def is_duplicate(question: str, messages: list) -> bool:
    return any(question_similarity(question, q) >= DUP_THRESHOLD for q in _asked_questions(messages))


def _get_llm(temperature: float, think: bool = False, model: str | None = None, num_predict: int | None = None):
    return index_llm(model=model or settings.ollama_model, temperature=temperature,
                     num_predict=num_predict, thinking=think)


def _parse_json(text: str) -> dict:
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    return {}


def _to_transcript(messages: list) -> str:
    lines = []
    for m in messages:
        label = "사용자" if m["role"] == "user" else "코치"
        lines.append(f"{label}: {m['content']}")
    return "\n".join(lines)


# ── 노드 1: 정보 추출 ──────────────────────────────────────────────────────────

def extract_node(state: PersonaAgentState) -> dict:
    """전체 대화를 분석해 수집된 정보를 JSON으로 추출하고 missing_fields를 계산."""
    system = (_PROMPTS / "persona_extract.txt").read_text(encoding="utf-8")
    transcript = _to_transcript(state["messages"])

    llm = _get_llm(settings.temp_extract, model=settings.ollama_question_model, num_predict=settings.ollama_num_predict_extract)
    try:
        resp = llm.chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=f"[대화 내용]\n{transcript}"),
        ])
        raw = resp.message.content
    except Exception:
        raw = "{}"

    collected = _parse_json(raw)
    collected = {k: v for k, v in collected.items() if v and v != "null"}
    missing = [f for f in REQUIRED_FIELDS if not collected.get(f)]

    return {"collected_info": collected, "missing_fields": missing}


# ── 노드 2: 기본 질문 (LLM 없음) ───────────────────────────────────────────────

def base_interview_node(state: PersonaAgentState) -> dict:
    """메시지 수 기반으로 다음 base 질문 선택. extract LLM 호출 없이 즉시 응답."""
    # 질문 인덱스는 지금까지 보낸 base 질문 수(=assistant 메시지 수)로 센다.
    # route_initial 이 n_assistant 로 base 단계를 판정하므로 같은 기준을 써야
    # 두 카운터가 어긋나 같은 질문을 반복하지 않는다(예: 인사말부터 시작해 n_user=0인 경우).
    n_assistant = sum(1 for m in state["messages"] if m["role"] == "assistant")
    idx = min(n_assistant, len(REQUIRED_FIELDS) - 1)
    next_field = REQUIRED_FIELDS[idx]
    question = BASE_QUESTIONS[next_field]

    has_greeted = n_assistant > 0
    if not has_greeted:   # 온보딩을 처음부터 다시 하면 지난번에 미리 만들어 둔 질문은 버린다
        from app.utils.prefetch import pop_prefetched
        pop_prefetched(state["user_id"])
    if not has_greeted:
        text = f"안녕하세요! 맞춤 코칭을 위해 몇 가지만 여쭤볼게요.\n\n{question}"
    else:
        prev_field = REQUIRED_FIELDS[idx - 1] if idx > 0 else None
        reaction = _get_reaction(state["messages"], prev_field)
        text = f"{reaction}{question}"

    write_token(text)
    return {"messages": [{"role": "assistant", "content": text}]}


# ── 노드 3: 추가 질문 (LLM, 맥락 기반) ────────────────────────────────────────

def _generate_followup(state: PersonaAgentState, rejected: list[str]) -> str:
    """LLM 으로 추가 질문 하나를 만든다 (스트리밍하지 않음 — 중복 검사 뒤에 내보낸다)."""
    system = (_PROMPTS / "persona_followup.txt").read_text(encoding="utf-8")
    info_text = json.dumps(state["collected_info"], ensure_ascii=False, indent=2)
    messages = state["messages"]
    transcript = _to_transcript(messages)
    remaining = 6 - state.get("followup_count", 0)
    asked = "\n".join(f"- {q}" for q in _asked_questions(messages))

    user_content = (
        f"[수집된 정보]\n{info_text}\n\n"
        f"[전체 대화]\n{transcript}\n\n"
        f"[이미 한 질문 — 같은 질문은 물론, 같은 주제를 말만 바꿔 다시 묻지 마세요]\n{asked}\n\n"
        f"[남은 추가 질문 가능 횟수]: {remaining}회"
    )
    # 미리 만들기(prefetch): 마지막 질문의 답을 아직 모른다 — 그 질문과 다른 주제로, 답에 기대지 않는 질문을 만든다
    if messages and messages[-1]["role"] == "assistant":
        user_content += (
            f"\n\n[아직 답을 기다리는 질문]\n{messages[-1]['content']}\n"
            "이 질문의 답은 아직 모릅니다. 이 질문과 다른 주제로, 이 답에 기대지 않는 다음 질문을 하나 만드세요."
        )
    if rejected:
        user_content += "\n\n[방금 만든 질문 — 이미 한 질문과 겹쳐서 쓸 수 없음]\n" + "\n".join(f"- {q}" for q in rejected)

    llm = _get_llm(settings.temp_interview, model=settings.ollama_interview_model, num_predict=settings.ollama_num_predict_question)
    text = ""
    for chunk in llm.stream_chat([
        ChatMessage(role=MessageRole.SYSTEM, content=system),
        ChatMessage(role=MessageRole.USER, content=user_content),
    ]):
        if chunk.delta:
            text += chunk.delta
    text = text.strip()
    # 역할 레이블이 포함된 경우 첫 번째 레이블 이전 텍스트만 사용
    for label in ("사용자:", "코치:", "AI:", "User:", "Assistant:"):
        if label in text:
            text = text[:text.index(label)].strip()
            break
    return text


def followup_node(state: PersonaAgentState) -> dict:
    """수집된 정보를 바탕으로 추가 질문 생성. 미리 만들어 둔 질문이 있으면 그걸 쓴다.

    이미 한 질문과 겹치면 버리고 다시 만든다. 두 번 다시 만들어도 겹치면
    같은 질문을 또 하는 대신 인터뷰를 마친다(정보가 충분하다고 본다).
    """
    from app.utils.prefetch import pop_prefetched
    prefetched = pop_prefetched(state["user_id"])
    if prefetched and not is_duplicate(prefetched, state["messages"]):
        write_token(prefetched)
        return {
            "followup_count": state.get("followup_count", 0) + 1,
            "messages": [{"role": "assistant", "content": prefetched}],
        }
    if prefetched:
        logging.getLogger(__name__).info("[persona] 미리 만든 질문이 겹쳐서 버림: %s", prefetched[:60])

    rejected: list[str] = []
    text = ""
    try:
        for _ in range(3):
            text = _generate_followup(state, rejected)
            if FOLLOWUP_DONE_MARKER in text or not is_duplicate(text, state["messages"]):
                break
            logging.getLogger(__name__).info("[persona] 겹치는 질문 다시 만들기: %s", text[:60])
            rejected.append(text)
        else:
            return {"followup_complete": True}
    except Exception as e:
        text = f"⚠️ Ollama 연결 실패: {e}\n\n`ollama pull {settings.ollama_model}` 을 실행해주세요."

    if FOLLOWUP_DONE_MARKER in text:
        return {"followup_complete": True}

    write_token(text)
    return {
        "followup_count": state.get("followup_count", 0) + 1,
        "messages": [{"role": "assistant", "content": text}],
    }


# ── 노드 4: 페르소나 합성 ──────────────────────────────────────────────────────

def _fetch_pghd_context(user_id: str) -> str:
    """최근 7일 PGHD + 유저 기본 정보를 텍스트로 반환."""
    import statistics
    from datetime import date, timedelta
    from app.db.sql_store import get_session, DailyStats, User

    session = get_session()
    try:
        user = session.query(User).filter_by(user_id=user_id).first()
        cutoff = date.today() - timedelta(days=7)
        stats = (
            session.query(DailyStats)
            .filter(DailyStats.user_id == user_id, DailyStats.date >= cutoff)
            .order_by(DailyStats.date)
            .all()
        )
    finally:
        session.close()

    lines = []

    if user:
        parts = [f"이름: {user.name}"]
        if user.age:
            parts.append(f"나이: {user.age}세")
        if user.gender:
            parts.append(f"성별: {user.gender}")
        lines.append("[사용자 기본 정보]\n" + ", ".join(parts))

    if stats:
        steps   = [s.step_count      for s in stats if s.step_count      is not None]
        active  = [s.active_minutes  for s in stats if s.active_minutes  is not None]
        sleep   = [s.sleep_hours     for s in stats if s.sleep_hours     is not None]
        hr      = [s.heart_rate_avg  for s in stats if s.heart_rate_avg  is not None]
        rows = [f"최근 {len(stats)}일 평균 PGHD:"]
        if steps:  rows.append(f"  걸음수: {statistics.mean(steps):.0f}보")
        if active: rows.append(f"  활동시간: {statistics.mean(active):.0f}분")
        if sleep:  rows.append(f"  수면: {statistics.mean(sleep):.1f}시간")
        if hr:     rows.append(f"  안정 심박수: {statistics.mean(hr):.0f}bpm")
        lines.append("[최근 7일 PGHD 요약]\n" + "\n".join(rows))
    else:
        lines.append("[최근 7일 PGHD 요약]\n  데이터 없음")

    return "\n\n".join(lines)


def synthesize_node(state: PersonaAgentState) -> dict:
    """수집된 정보 + 전체 대화 + PGHD로 구조화된 페르소나 생성."""
    write_event({"type": "persona_start"})

    pghd_context = _fetch_pghd_context(state["user_id"])
    system = (_PROMPTS / "persona_synthesize.txt").read_text(encoding="utf-8")
    info_text = json.dumps(state["collected_info"], ensure_ascii=False, indent=2)
    transcript = _to_transcript(state["messages"])

    llm = _get_llm(settings.temp_synthesize, think=True)  # 페르소나 생성만 think 활성화 (26b)
    try:
        chunks = llm.stream_chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(
                role=MessageRole.USER,
                content=(
                    f"{pghd_context}\n\n"
                    f"[수집된 정보]\n{info_text}\n\n"
                    f"[전체 대화]\n{transcript}"
                ),
            ),
        ])
        persona_text = ""
        for chunk in chunks:
            if chunk.delta:
                persona_text += chunk.delta
                write_token(chunk.delta)
    except Exception as e:
        persona_text = f"⚠️ 페르소나 생성 실패: {e}"
        write_token(persona_text)

    reply = f"인터뷰가 완료되었습니다! 아래와 같이 페르소나를 생성했어요.\n\n{persona_text}"
    return {
        "persona_text": persona_text,
        "messages": [{"role": "assistant", "content": reply}],
    }


# ── 노드 5: ChromaDB 저장 ──────────────────────────────────────────────────────

def save_node(state: PersonaAgentState) -> dict:
    if state.get("persona_text"):
        save_persona(state["user_id"], state["persona_text"])
    return {"persona_saved": True}
