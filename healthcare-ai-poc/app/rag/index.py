from llama_index.core import VectorStoreIndex, Settings
from app.db.vector_store import get_storage_context
from app.rag.embedding import get_embed_model
from app.llm import index_llm
from app.config import settings as cfg


def _configure():
    Settings.llm = index_llm(model=cfg.ollama_model, temperature=0.2, timeout=120.0)
    Settings.embed_model = get_embed_model()


def get_persona_index(collection_name: str = "persona_vectors") -> VectorStoreIndex:
    _configure()
    storage_context = get_storage_context(collection_name)
    return VectorStoreIndex.from_vector_store(
        storage_context.vector_store,
        storage_context=storage_context,
    )


def get_guideline_index(collection_name: str = "guideline_vectors") -> VectorStoreIndex:
    _configure()
    storage_context = get_storage_context(collection_name)
    return VectorStoreIndex.from_vector_store(
        storage_context.vector_store,
        storage_context=storage_context,
    )
