"""LLM 백엔드 추상화 — settings.llm_backend 로 ollama / vllm(OpenAI 호환) 전환.

기존 코드는 곳곳에서 llama_index `Ollama`, langchain `ChatOllama`, raw httpx `/api/chat`
를 직접 생성했다. 이 모듈이 그 생성을 한 곳으로 모아 백엔드(ollama|vllm)를 일괄 전환한다.

- index_llm()  : llama_index LLM (.chat()/.complete()) — 대부분의 에이전트/RAG가 사용
- chat_llm()   : langchain chat 모델 (react 도구 루프)
- raw_tool_call()/raw_text() : tools.py의 raw HTTP 호출 대체 (function-calling/분류)

모델 선택은 .env(settings)로 제어한다. vllm 모드는 2개 엔드포인트를 지원한다:
  - 메인(vllm_model @ vllm_base_url)         — 큰 모델
  - 질문(vllm_question_model @ vllm_question_base_url) — 작은 모델
호출부가 넘긴 model 힌트가 ollama_question_model 과 같으면 질문 엔드포인트로,
아니면 메인 엔드포인트로 보낸다. vllm_question_model 이 비어 있으면 메인으로 합친다.
"""
from __future__ import annotations

from app.config import settings


def _is_vllm() -> bool:
    return settings.llm_backend == "vllm"


def _vllm_target(model_hint: str | None) -> tuple[str, str]:
    """model 힌트로 (base_url, model_name) 결정 — 작은 모델이면 질문 엔드포인트."""
    if (
        model_hint
        and model_hint == settings.ollama_question_model
        and settings.vllm_question_model
    ):
        base = settings.vllm_question_base_url or settings.vllm_base_url
        return base, settings.vllm_question_model
    return settings.vllm_base_url, settings.vllm_model


def _thinking_extra_body(thinking: bool) -> dict:
    return {"chat_template_kwargs": {
        "enable_thinking": bool(thinking and settings.vllm_enable_thinking)
    }}


# ── llama_index LLM ──────────────────────────────────────────────────────────

def index_llm(
    *,
    model: str | None = None,
    temperature: float = 0.2,
    num_predict: int | None = None,
    timeout: float | None = None,
    thinking: bool = False,
):
    """llama_index LLM 인스턴스 반환 (.chat()/.complete() 호환)."""
    to = timeout if timeout is not None else settings.ollama_timeout

    if _is_vllm():
        from llama_index.llms.openai_like import OpenAILike

        base_url, model_name = _vllm_target(model)
        return OpenAILike(
            model=model_name,
            api_base=base_url,
            api_key=settings.vllm_api_key,
            is_chat_model=True,
            is_function_calling_model=True,
            temperature=temperature,
            max_tokens=num_predict,
            context_window=settings.vllm_context_window,
            timeout=to,
            additional_kwargs={"extra_body": _thinking_extra_body(thinking)},
        )

    from llama_index.llms.ollama import Ollama

    extra: dict = {"num_ctx": settings.ollama_num_ctx}   # 모델 재로드 방지 — config 설명 참고
    if num_predict:
        extra["num_predict"] = num_predict
    return Ollama(
        model=model or settings.ollama_model,
        base_url=settings.ollama_base_url,
        request_timeout=to,
        temperature=temperature,
        keep_alive=settings.ollama_keep_alive,
        thinking=thinking,
        # 비워 두면(-1) 모델 최대 길이(26B 는 256K)를 물어봐 보내서, 호출마다 길이가 달라 Ollama 가 모델을 다시 올렸다
        context_window=settings.ollama_num_ctx,
        additional_kwargs=extra,
    )


# ── langchain chat 모델 ──────────────────────────────────────────────────────

def chat_llm(*, model: str | None = None, temperature: float = 0.1, tools=None):
    """langchain chat 모델 반환. tools가 주어지면 bind_tools까지 적용."""
    if _is_vllm():
        from langchain_openai import ChatOpenAI

        base_url, model_name = _vllm_target(model)
        llm = ChatOpenAI(
            model=model_name,
            base_url=base_url,
            api_key=settings.vllm_api_key,
            temperature=temperature,
            timeout=settings.ollama_timeout,
        )
    else:
        from langchain_ollama import ChatOllama

        # timeout 필수 — 런너가 먹통이면 응답이 영영 안 와 ReAct 가 통째로 멈춘다(에러도 안 남).
        # ChatOllama 는 timeout 필드가 없어 client_kwargs 로 ollama Client 에 전달한다.
        llm = ChatOllama(
            model=model or settings.ollama_question_model,
            base_url=settings.ollama_base_url,
            temperature=temperature,
            keep_alive=settings.ollama_keep_alive,
            num_ctx=settings.ollama_num_ctx,   # 모델 재로드 방지 — config 설명 참고
            client_kwargs={"timeout": settings.ollama_timeout},
        )
    return llm.bind_tools(tools) if tools else llm


# ── raw chat (tools.py: function-calling / 경량 분류 — 질문 엔드포인트 사용) ──

def raw_tool_call(messages: list[dict], tools: list[dict], temperature: float = 0.1) -> list[dict]:
    """messages+tools로 한 번 호출해 tool_calls를 [{"name","arguments"}] 로 반환. 실패 시 []."""
    import json

    if _is_vllm():
        from openai import OpenAI

        base_url, model_name = _vllm_target(settings.ollama_question_model)
        client = OpenAI(base_url=base_url, api_key=settings.vllm_api_key)
        try:
            resp = client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=tools,
                temperature=temperature,
                timeout=settings.ollama_timeout,
                extra_body=_thinking_extra_body(False),
            )
            raw_calls = resp.choices[0].message.tool_calls or []
        except Exception:
            return []
        calls = []
        for c in raw_calls:
            args = c.function.arguments
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if c.function.name:
                calls.append({"name": c.function.name, "arguments": args or {}})
        return calls

    import httpx

    try:
        resp = httpx.post(
            f"{settings.ollama_base_url}/api/chat",
            json={
                "model": settings.ollama_question_model,
                "messages": messages,
                "tools": tools,
                "stream": False,
                "keep_alive": settings.ollama_keep_alive,
                "options": {"temperature": temperature, "num_ctx": settings.ollama_num_ctx},
            },
            timeout=settings.ollama_timeout,
        )
        resp.raise_for_status()
        raw_calls = resp.json().get("message", {}).get("tool_calls") or []
    except Exception:
        return []
    calls = []
    for c in raw_calls:
        fn = c.get("function", {})
        name = fn.get("name")
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        if name:
            calls.append({"name": name, "arguments": args or {}})
    return calls


def raw_vision(prompt: str, image_b64: str, temperature: float = 0.0) -> str:
    """이미지 1장 + 텍스트 프롬프트로 멀티모달 모델을 한 번 호출해 평문 응답을 반환. 실패 시 "".

    - ollama: /api/chat 의 message.images(base64 리스트)로 전송(gemma4 등 멀티모달).
    - vllm(OpenAI 호환): content 배열에 image_url(data URI)로 전송.
    비전 판정은 메인(큰) 모델을 사용한다 — 작은 질문 모델은 비전 미지원일 수 있음.
    """
    if _is_vllm():
        from openai import OpenAI

        client = OpenAI(base_url=settings.vllm_base_url, api_key=settings.vllm_api_key)
        try:
            resp = client.chat.completions.create(
                model=settings.vllm_model,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                    ],
                }],
                temperature=temperature,
                timeout=settings.ollama_timeout,
                extra_body=_thinking_extra_body(False),
            )
            return resp.choices[0].message.content or ""
        except Exception:
            return ""

    import httpx

    try:
        resp = httpx.post(
            f"{settings.ollama_base_url}/api/chat",
            json={
                "model": settings.ollama_model,
                "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
                "stream": False,
                "keep_alive": settings.ollama_keep_alive,
                "options": {"temperature": temperature, "num_ctx": settings.ollama_num_ctx},
            },
            timeout=settings.ollama_timeout,
        )
        resp.raise_for_status()
        return resp.json().get("message", {}).get("content") or ""
    except Exception:
        return ""


def raw_text(messages: list[dict], temperature: float = 0.0) -> str:
    """messages로 한 번 호출해 평문 응답을 반환. 실패 시 ""."""
    if _is_vllm():
        from openai import OpenAI

        base_url, model_name = _vllm_target(settings.ollama_question_model)
        client = OpenAI(base_url=base_url, api_key=settings.vllm_api_key)
        try:
            resp = client.chat.completions.create(
                model=model_name,
                messages=messages,
                temperature=temperature,
                timeout=settings.ollama_timeout,
                extra_body=_thinking_extra_body(False),
            )
            return resp.choices[0].message.content or ""
        except Exception:
            return ""

    import httpx

    try:
        resp = httpx.post(
            f"{settings.ollama_base_url}/api/chat",
            json={
                "model": settings.ollama_question_model,
                "messages": messages,
                "stream": False,
                "keep_alive": settings.ollama_keep_alive,
                "options": {"temperature": temperature, "num_ctx": settings.ollama_num_ctx},
            },
            timeout=settings.ollama_timeout,
        )
        resp.raise_for_status()
        return resp.json().get("message", {}).get("content") or ""
    except Exception:
        return ""
