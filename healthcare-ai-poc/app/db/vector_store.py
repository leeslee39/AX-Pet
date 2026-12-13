import chromadb
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.core import StorageContext
from app.config import settings

_client: chromadb.ClientAPI | None = None


def get_chroma_client() -> chromadb.ClientAPI:
    global _client
    if _client is None:
        if settings.chroma_mode == "server":
            _client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        else:
            _client = chromadb.PersistentClient(path=settings.chroma_local_path)
    return _client


def get_vector_store(collection_name: str = "persona_vectors") -> ChromaVectorStore:
    collection = get_chroma_client().get_or_create_collection(collection_name)
    return ChromaVectorStore(chroma_collection=collection)


def get_storage_context(collection_name: str = "persona_vectors") -> StorageContext:
    return StorageContext.from_defaults(vector_store=get_vector_store(collection_name))
