import os
import json
import streamlit as st
import httpx

API_BASE = "http://localhost:8000/api"
# 개발용 화면은 관리자 키로 부른다 (.env 의 ADMIN_KEY 와 같은 값) — 설정 API·다른 사용자 데이터 접근
ADMIN_HEADERS = {"X-Admin-Key": os.environ.get("ADMIN_KEY", "")}
TIMEOUT = 360

st.set_page_config(page_title="AI 신체활동 코치", layout="centered")
st.title("AI 신체활동 증진 서비스")

# ── 사이드바 ──────────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("설정")
    user_id = st.text_input("사용자 ID", value="user_001")

    prev_session = st.session_state.get("session_type")
    session_type = st.selectbox(
        "세션 유형",
        ["onboarding", "daily_coaching", "counseling"],
        format_func=lambda x: {
            "onboarding": "온보딩",
            "daily_coaching": "일일 코칭",
            "counseling": "상담",
        }[x],
    )

    if prev_session and prev_session != session_type:
        st.session_state.messages = []
        st.session_state.api_history = []
        st.session_state.pending_choices = []
        st.session_state.pop("_greeted", None)
    st.session_state["session_type"] = session_type

    st.divider()
    st.subheader("Ollama 서버")

    if "ollama_url" not in st.session_state:
        try:
            resp = httpx.get(f"{API_BASE}/settings/", headers=ADMIN_HEADERS, timeout=5)
            st.session_state.ollama_url = resp.json().get("ollama_base_url", "http://192.168.4.3:11434")
        except Exception:
            st.session_state.ollama_url = "http://192.168.4.3:11434"

    new_url = st.text_input("Ollama URL", value=st.session_state.ollama_url)
    if st.button("적용"):
        try:
            resp = httpx.patch(
                f"{API_BASE}/settings/ollama-url",
                json={"base_url": new_url},
                headers=ADMIN_HEADERS,
                timeout=5,
            )
            st.session_state.ollama_url = resp.json()["ollama_base_url"]
            st.success(f"변경됨: {st.session_state.ollama_url}")
        except Exception as e:
            st.error(f"오류: {e}")

    st.divider()
    if st.button("코칭 플랜 즉시 생성"):
        with st.spinner("코치 Agent 실행 중..."):
            try:
                resp = httpx.post(
                    f"{API_BASE}/coach/trigger/{user_id}",
                    headers=ADMIN_HEADERS,
                    timeout=TIMEOUT,
                )
                plan = resp.json().get("coaching_plan", "플랜 없음")
                st.success(plan)
            except Exception as e:
                st.error(f"오류: {e}")

    if st.button("대화 초기화"):
        st.session_state.messages = []
        st.session_state.api_history = []
        st.session_state.pending_choices = []
        st.rerun()

# ── 상태 초기화 ───────────────────────────────────────────────────────────────
if "messages" not in st.session_state:
    st.session_state.messages = []
if "api_history" not in st.session_state:
    st.session_state.api_history = []
if "pending_choices" not in st.session_state:
    st.session_state.pending_choices = []

# ── 에이전트 자동 인사 (onboarding / counseling 진입 시) ─────────────────────
if (session_type in ("onboarding", "counseling")
        and not st.session_state.messages
        and not st.session_state.get("_greeted")):
    st.session_state["_greeted"] = True
    st.session_state["_auto_prompt"] = "시작"
    st.session_state["_hide_user_msg"] = True
    st.rerun()

# ── 대화 렌더링 ───────────────────────────────────────────────────────────────
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])

# ── 상담 객관식 선택지 렌더링 ─────────────────────────────────────────────────
if session_type == "counseling" and st.session_state.pending_choices:
    cols = st.columns(len(st.session_state.pending_choices))
    for i, (col, choice) in enumerate(zip(cols, st.session_state.pending_choices)):
        if col.button(choice, key=f"choice_{i}_{choice}", use_container_width=True):
            st.session_state["_auto_prompt"] = choice
            st.session_state.pending_choices = []
            st.rerun()

# ── 입력 처리 ─────────────────────────────────────────────────────────────────
# 버튼 클릭(선택지 또는 시작) 또는 직접 입력 처리
prompt: str | None = None
hide_user_msg: bool = False

if "_auto_prompt" in st.session_state:
    prompt = st.session_state.pop("_auto_prompt")
    hide_user_msg = st.session_state.pop("_hide_user_msg", False)
    st.session_state.pending_choices = []

if typed := st.chat_input("직접 입력하세요..."):
    prompt = typed
    st.session_state.pending_choices = []

if prompt:
    if not hide_user_msg:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.write(prompt)

    result_meta: dict = {}

    def _sse_stream():
        """SSE 스트림에서 token yield, choices/done은 session_state에 저장."""
        with httpx.Client(timeout=TIMEOUT, headers=ADMIN_HEADERS) as client:
            with client.stream(
                "POST",
                f"{API_BASE}/chat/",
                json={
                    "user_id": user_id,
                    "session_type": session_type,
                    "message": prompt,
                    "history": st.session_state.api_history,
                },
            ) as response:
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = json.loads(line[6:])
                    if data["type"] == "token":
                        yield data["content"]
                    elif data["type"] == "choices":
                        st.session_state.pending_choices = data["options"]
                    elif data["type"] == "done":
                        result_meta.update(data)

    try:
        with st.chat_message("assistant"):
            response_text = st.write_stream(_sse_stream())
    except Exception as e:
        response_text = f"서버 연결 오류: {e}"
        with st.chat_message("assistant"):
            st.write(response_text)

    if response_text:
        st.session_state.messages.append({"role": "assistant", "content": response_text})
    st.session_state.api_history = result_meta.get("history", st.session_state.api_history)

    if result_meta.get("persona_updated"):
        st.toast("페르소나가 갱신되었습니다!", icon="✅")

    st.rerun()
