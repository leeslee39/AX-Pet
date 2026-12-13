"""임베딩 모델 싱글톤 — BAAI/bge-m3는 로딩 비용이 커서 프로세스당 1회만 생성한다.

이전에는 query_guidelines·index 등이 호출될 때마다 HuggingFaceEmbedding을
새로 인스턴스화해 매 RAG 검색마다 모델을 재로딩했다. 여기서 캐싱해 공유한다.
"""
from __future__ import annotations

from llama_index.embeddings.huggingface import HuggingFaceEmbedding

from app.config import settings as cfg

_embed_model: HuggingFaceEmbedding | None = None


def get_embed_model() -> HuggingFaceEmbedding:
    """프로세스 전역에서 공유하는 임베딩 모델 인스턴스를 반환한다."""
    global _embed_model
    if _embed_model is None:
        _embed_model = HuggingFaceEmbedding(model_name=cfg.embed_model)
    return _embed_model
