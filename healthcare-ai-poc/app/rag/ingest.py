"""
신체활동 가이드라인 PDF/MD를 guideline_vectors ChromaDB 컬렉션에 인제스트.

사용법:
    python -m app.rag.ingest
    python -m app.rag.ingest --force   # 기존 컬렉션 강제 재빌드
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

RAG_DOCS_DIR = Path(__file__).parent.parent / "data" / "rag_documents"
COLLECTION_NAME = "guideline_vectors"
SUPPORTED_SUFFIXES = {".pdf", ".txt", ".md", ".markdown"}
CHUNK_SIZE = 700
CHUNK_OVERLAP = 120


def _source_files(source_dir: Path) -> list[Path]:
    return sorted(
        p for p in source_dir.rglob("*")
        if p.is_file()
        and p.name.lower() != "readme.md"
        and p.suffix.lower() in SUPPORTED_SUFFIXES
    )


def _fingerprint(paths: list[Path]) -> str:
    h = hashlib.sha256(b"guideline-v1")
    for p in paths:
        stat = p.stat()
        h.update(str(p).encode())
        h.update(str(stat.st_size).encode())
        h.update(str(stat.st_mtime_ns).encode())
    return h.hexdigest()


def _clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("​", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?m)^\s*\d+\s*$", "", text)
    return text.strip()


def _include_page(path: Path, page_number: int) -> bool:
    name = path.name
    if "지역사회 통합건강증진사업안내" in name:
        return 10 <= page_number <= 80
    if "한국인을 위한 신체활동 지침서" in name:
        return page_number >= 6
    if "WHO 신체활동" in name:
        return page_number >= 5
    return True


def _scalar_meta(meta: dict) -> dict:
    result = {}
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            result[k] = v
        else:
            result[k] = json.dumps(v, ensure_ascii=False)
    return result


def _load_pdf(path: Path) -> list:
    from pypdf import PdfReader
    from llama_index.core import Document

    docs = []
    for i, page in enumerate(PdfReader(str(path)).pages, start=1):
        if not _include_page(path, i):
            continue
        text = _clean_text(page.extract_text() or "")
        if not text:
            continue
        docs.append(Document(
            text=text,
            metadata=_scalar_meta({"source": path.name, "page": i, "file_type": "pdf"}),
        ))
    return docs


def _load_text(path: Path) -> list:
    from llama_index.core import Document
    return [Document(
        text=_clean_text(path.read_text(encoding="utf-8")),
        metadata=_scalar_meta({"source": path.name, "file_type": path.suffix.lstrip(".")}),
    )]


def build_guideline_index(force: bool = False) -> int:
    """PDF/MD 문서를 청킹·임베딩해 guideline_vectors에 저장. 반환값: 저장된 노드 수."""
    from llama_index.core import Settings, StorageContext, VectorStoreIndex
    from llama_index.core.node_parser import SentenceSplitter

    from app.config import settings as cfg
    from app.db.vector_store import get_chroma_client
    from app.rag.embedding import get_embed_model

    paths = _source_files(RAG_DOCS_DIR)
    if not paths:
        raise FileNotFoundError(f"RAG 문서가 없습니다: {RAG_DOCS_DIR}")

    client = get_chroma_client()
    fp = _fingerprint(paths)

    # 이미 빌드된 경우 스킵
    if not force:
        try:
            col = client.get_collection(COLLECTION_NAME)
            meta = col.metadata or {}
            if meta.get("fingerprint") == fp and col.count() > 0:
                print(f"[ingest] 이미 최신 상태 ({col.count()} chunks). 스킵.")
                return 0
        except Exception:
            pass

    # 컬렉션 재생성
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    col = client.create_collection(
        COLLECTION_NAME,
        metadata={"hnsw:space": "cosine", "fingerprint": fp},
    )

    # 문서 로드
    documents = []
    for path in paths:
        if path.suffix.lower() == ".pdf":
            documents.extend(_load_pdf(path))
        else:
            documents.extend(_load_text(path))

    if not documents:
        raise RuntimeError("텍스트를 추출할 수 있는 문서가 없습니다.")

    # 임베딩 & 인덱스 저장
    from llama_index.vector_stores.chroma import ChromaVectorStore

    embed_model = get_embed_model()
    Settings.embed_model = embed_model
    Settings.llm = None

    parser = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    nodes = parser.get_nodes_from_documents(documents)
    for i, node in enumerate(nodes, start=1):
        node.metadata = _scalar_meta(node.metadata)
        src = node.metadata.get("source", "doc")
        pg = node.metadata.get("page", "na")
        node.id_ = f"{src}:p{pg}:c{i}"

    vector_store = ChromaVectorStore(chroma_collection=col)
    storage_ctx = StorageContext.from_defaults(vector_store=vector_store)
    VectorStoreIndex(nodes, storage_context=storage_ctx, embed_model=embed_model)

    print(f"[ingest] 완료: {len(documents)}개 페이지 → {len(nodes)}개 청크 저장.")
    return len(nodes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="기존 컬렉션 강제 재빌드")
    args = parser.parse_args()
    build_guideline_index(force=args.force)
