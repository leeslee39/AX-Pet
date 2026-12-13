import re
from pathlib import Path
from llama_index.core import VectorStoreIndex, Document, Settings
from llama_index.core.llms import ChatMessage, MessageRole
from app.llm import index_llm
from app.db.vector_store import get_chroma_client, get_storage_context
from app.rag.embedding import get_embed_model
from app.config import settings as cfg

_PROMPT_DIR = Path(__file__).parent.parent / "prompts"
_COMPRESS_THRESHOLD = 2000

# 페르소나에 함께 보관되는 후행 섹션들.
# - [탐색 목표]: 에이전트가 사용자를 더 알기 위해 세운 자율 탐색 목표(강화가 생성·교체, 상담이 추구).
# - [변경 이력]: 축 변경 내역. 컴팩트 시 최근 N건만 남기고 오래된 것부터 잘린다.
EXPLORATION_HEADER = "[탐색 목표]"
HISTORY_HEADER = "[변경 이력]"
_SECTION_HEADERS = (EXPLORATION_HEADER, HISTORY_HEADER)
_MAX_HISTORY_ENTRIES = 10

_COLLECTION = "persona_vectors"
_embed_ready = False


def extract_section(persona: str, header: str) -> list[str]:
    """페르소나의 특정 섹션('- '로 시작하는 항목 줄들)을 추출."""
    out, cap = [], False
    for ln in persona.splitlines():
        s = ln.strip()
        if s == header:
            cap = True
            continue
        if cap:
            if s.startswith("- "):
                out.append(s)
            elif s == "":
                continue
            else:               # 다른 섹션/내용 시작 → 종료
                cap = False
    return out


def split_body(persona: str) -> str:
    """후행 섹션([탐색 목표]·[변경 이력]) 이전의 본문(8/11축 + 이벤트 로그)만 반환."""
    idxs = [persona.find(h) for h in _SECTION_HEADERS if persona.find(h) != -1]
    return (persona[:min(idxs)].rstrip() if idxs else persona.rstrip())


def rebuild_persona(body: str, exploration: list[str], history: list[str]) -> str:
    """본문 + [탐색 목표] + [변경 이력](최근 N건)을 표준 순서로 합친다."""
    parts = [body.rstrip()]
    if exploration:
        parts.append(EXPLORATION_HEADER + "\n" + "\n".join(exploration))
    if history:
        parts.append(HISTORY_HEADER + "\n" + "\n".join(history[-_MAX_HISTORY_ENTRIES:]))
    return "\n\n".join(parts)


def _ensure_embed():
    global _embed_ready
    if not _embed_ready:
        Settings.embed_model = get_embed_model()
        Settings.chunk_size = 2048   # 페르소나 텍스트를 단일 청크로 유지
        Settings.chunk_overlap = 0
        _embed_ready = True


# 확신도 태그를 표준형 〔확신: X〕로 통일 — LLM이 〔확인〕/〔확신:확인〕 등 어떤 변형으로 내든
# 저장 시점에 정규화해 다운스트림 파싱(자율 탐색 등)이 형식 드리프트에 영향받지 않게 한다.
_CONF_TAG = re.compile(r'〔[^〕]*?(확인|관찰|추론|없음)[^〕]*?〕')


def _normalize_confidence_tags(text: str) -> str:
    return _CONF_TAG.sub(lambda m: f"〔확신: {m.group(1)}〕", text)


def save_persona(user_id: str, persona_text: str) -> None:
    """페르소나 텍스트를 임베딩하여 ChromaDB에 upsert한다."""
    persona_text = _normalize_confidence_tags(persona_text)
    _ensure_embed()
    collection = get_chroma_client().get_or_create_collection(_COLLECTION)

    # 기존 페르소나 삭제
    existing = collection.get(where={"user_id": user_id})
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    doc = Document(
        text=persona_text,
        metadata={"user_id": user_id},
        id_=f"persona_{user_id}",
    )
    VectorStoreIndex.from_documents(
        [doc],
        storage_context=get_storage_context(_COLLECTION),
        show_progress=False,
    )


def compress_persona_if_needed(user_id: str) -> None:
    """페르소나가 임계값을 초과하면 본문은 LLM으로 압축하고, 변경 이력은 최근 N건만 남긴다.

    변경 이력은 페르소나와 함께 보관되며, 컴팩트가 일어날 때 오래된 항목부터 잘린다."""
    persona = load_persona(user_id)
    if not persona or len(persona) < _COMPRESS_THRESHOLD:
        return

    body = split_body(persona)
    exploration = extract_section(persona, EXPLORATION_HEADER)
    history = extract_section(persona, HISTORY_HEADER)
    compressed_body = body
    try:
        system = (_PROMPT_DIR / "persona_compress.txt").read_text(encoding="utf-8")
        llm = index_llm(model=cfg.ollama_question_model, temperature=0.2)
        resp = llm.chat([
            ChatMessage(role=MessageRole.SYSTEM, content=system),
            ChatMessage(role=MessageRole.USER, content=body),
        ])
        compressed = resp.message.content.strip()
        if compressed and len(compressed) < len(body):
            compressed_body = compressed
    except Exception:
        pass  # 본문 압축 실패 시 원본 본문 유지

    # 본문은 압축, [탐색 목표]는 보존, [변경 이력]은 최근 N건만(오래된 것부터 잘림)
    new_persona = rebuild_persona(compressed_body, exploration, history)
    if new_persona != persona:
        save_persona(user_id, new_persona)


def load_persona(user_id: str) -> str | None:
    """ChromaDB에서 사용자 페르소나 텍스트를 직접 조회한다."""
    try:
        collection = get_chroma_client().get_or_create_collection(_COLLECTION)
        results = collection.get(
            where={"user_id": user_id},
            include=["documents"],
        )
        if results["documents"]:
            return results["documents"][0]
    except Exception:
        pass
    return None
