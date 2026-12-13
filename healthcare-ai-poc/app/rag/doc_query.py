from __future__ import annotations

from llama_index.core import Settings, VectorStoreIndex
from llama_index.vector_stores.chroma import ChromaVectorStore

from app.config import settings as cfg
from app.db.vector_store import get_chroma_client
from app.rag.embedding import get_embed_model

_NOISE = ("측정", "평가도구", "파울", "구름판", "윗몸", "기록한다", "모둠발", "행정사항", "성과관리")
_LOW = ("짧게 산책", "스트레칭", "앉아있는 시간", "적은 양", "낮은 강도", "천천히", "가볍게")
_LIGHT = ("걷기", "스트레칭", "유연성", "일상", "나누어")
_MODERATE = ("중강도", "빠르게 걷기", "근력", "유산소", "신체활동 예시")
_HIGH = ("고강도", "중-고강도", "중고강도", "격렬", "주 5회", "1회 60분")


def _query_intensity(query: str) -> str:
    """쿼리가 겨냥하는 활동 강도를 low / light / moderate 로 분류.

    level_hint 값(생활 밀착형 / 경량 루틴 / 중강도)을 정확히 잡아내기 위한 분기.
    """
    if "중강도" in query or "근력" in query:
        return "moderate"
    if any(t in query for t in ("생활 밀착", "낮은", "피로", "부담")):
        return "low"
    return "light"  # "경량 루틴" 및 기본값


def _rerank(text: str, base_score: float, query: str) -> float:
    score = base_score
    intensity = _query_intensity(query)

    if intensity == "moderate":
        score += sum(0.07 for t in _MODERATE if t in text)
    elif intensity == "low":
        score += sum(0.08 for t in _LOW if t in text)
        score -= sum(0.10 for t in _HIGH if t in text)
        if "중강도" in text and not any(t in text for t in ("스트레칭", "앉아있는")):
            score -= 0.08
    else:  # light — 경량 루틴: 고강도 프로그램 지침을 밀어냄
        score += sum(0.06 for t in _LIGHT if t in text)
        score -= sum(0.10 for t in _HIGH if t in text)
        if "중강도" in text and not any(t in text for t in ("걷기", "스트레칭", "유연성")):
            score -= 0.05

    score -= sum(0.08 for t in _NOISE if t in text)
    return score


def query_guidelines(query: str, top_k: int = 3) -> str:
    """
    신체활동 가이드라인 RAG 검색. 결과를 코칭 프롬프트에 삽입할 문자열로 반환.
    guideline_vectors 컬렉션이 비어 있으면 빈 문자열 반환.
    """
    try:
        client = get_chroma_client()
        col = client.get_collection("guideline_vectors")
        if col.count() == 0:
            return ""
    except Exception:
        return ""

    try:
        embed_model = get_embed_model()
        Settings.embed_model = embed_model
        Settings.llm = None

        vector_store = ChromaVectorStore(chroma_collection=col)
        index = VectorStoreIndex.from_vector_store(vector_store=vector_store, embed_model=embed_model)
        retriever = index.as_retriever(similarity_top_k=top_k * 4)

        candidates = []
        for nws in retriever.retrieve(query):
            text = nws.node.get_content(metadata_mode="none")
            meta = dict(nws.node.metadata or {})
            reranked = _rerank(text, float(nws.score or 0), query)
            candidates.append((reranked, text, meta))

        candidates.sort(reverse=True, key=lambda x: x[0])
        top = candidates[:top_k]

        lines = []
        for _, text, meta in top:
            src = meta.get("source", "가이드라인")
            pg = meta.get("page")
            label = f"{src} p.{pg}" if pg else src
            lines.append(f"[{label}]\n{text[:600]}")
        return "\n\n".join(lines)
    except Exception:
        return ""
