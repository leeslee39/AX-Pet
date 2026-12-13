"""보사연 2차 RAG 원자료 인제스트.

컬렉션 구성:
  - guideline_vectors : 텍스트 PDF + HWPX/HWP 문서(+ ocr_text/ 사이드카 텍스트)
  - coaching_vectors  : 대외비 집중상담 자동추천문장(건강/영양/운동) + 운동 MET DB (행 단위)

임베딩 제외:
  - 거대 영양 성분 DB(음식DB 19,495건 / 가공식품 277,074건)  → SQL 조회용
  - RAG 검토_국립공주대학교.xlsx                             → 메타데이터

사용법:
    python -m app.rag.ingest_source                # 전체 빌드(guideline + coaching)
    python -m app.rag.ingest_source --only guideline
    python -m app.rag.ingest_source --only coaching
    python -m app.rag.ingest_source --force        # 지문 무시하고 재빌드
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

SOURCE_DIR = Path(__file__).parent.parent / "data" / "rag_source"
OCR_TEXT_DIR = Path(__file__).parent.parent / "data" / "ocr_text"
GUIDELINE_COLLECTION = "guideline_vectors"
COACHING_COLLECTION = "coaching_vectors"
CHUNK_SIZE = 700
CHUNK_OVERLAP = 120

# 임베딩 제외 파일(파일명 부분 일치)
EXCLUDE_SUBSTR = ("음식DB", "가공식품", "RAG 검토")
# coaching_vectors 로 가는 대외비 구조화 xlsx
COACHING_SENTENCE_SUBSTR = "집중상담 자동 추천문장"
MET_DB_SUBSTR = "운동종목 DB"


# ---------------------------------------------------------------- 공통 유틸
def _clean_text(text: str) -> str:
    # 잘못된 서로게이트/인코딩 불가 문자 제거(HWP/OCR 추출물에서 발생)
    text = text.encode("utf-8", "ignore").decode("utf-8", "ignore")
    text = text.replace("\x00", " ").replace("​", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?m)^\s*\d+\s*$", "", text)
    return text.strip()


def _include_page(name: str, page_number: int) -> bool:
    if "지역사회 통합건강증진사업안내" in name and "신체활동" in name:
        return 10 <= page_number <= 80
    if "한국인을 위한 신체활동 지침서" in name:
        return page_number >= 6
    if "WHO_신체활동" in name or "WHO 신체활동" in name:
        return page_number >= 5
    return True


def _scalar_meta(meta: dict) -> dict:
    out = {}
    for k, v in meta.items():
        if v is None or v == "":
            continue
        out[k] = v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)
    return out


def _category_of(path: Path) -> str:
    parts = path.parts
    for p in parts:
        if p.startswith(("01 ", "02 ", "03 ")):
            return p
    return "기타"


def _prefix_of(name: str) -> str:
    m = re.match(r"^([^_]+)_", name)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- 로더
def _load_pdf(path: Path):
    from pypdf import PdfReader
    from llama_index.core import Document

    docs = []
    cat = _category_of(path)
    pre = _prefix_of(path.name)
    for i, page in enumerate(PdfReader(str(path)).pages, start=1):
        if not _include_page(path.name, i):
            continue
        text = _clean_text(page.extract_text() or "")
        if len(text) < 20:
            continue
        docs.append(Document(text=text, metadata=_scalar_meta(
            {"source": path.name, "page": i, "file_type": "pdf",
             "category": cat, "topic": pre})))
    return docs


def _load_ocr_sidecar(path: Path):
    """ocr_text/<pdf-stem>.txt (페이지 구분 '\f') 를 읽어 페이지 단위 Document 로 변환."""
    from llama_index.core import Document

    side = OCR_TEXT_DIR / (path.stem + ".txt")
    if not side.exists():
        return []
    docs = []
    cat = _category_of(path)
    pre = _prefix_of(path.name)
    raw = side.read_text(encoding="utf-8")
    for chunk in raw.split("\f"):
        m = re.match(r"\s*\[PAGE (\d+)\]\s*", chunk)
        page = int(m.group(1)) if m else None
        body = _clean_text(chunk[m.end():] if m else chunk)
        if len(body) < 20:
            continue
        docs.append(Document(text=body, metadata=_scalar_meta(
            {"source": path.name, "page": page, "file_type": "pdf-ocr",
             "category": cat, "topic": pre})))
    return docs


def _load_hwpx(path: Path):
    from llama_index.core import Document

    z = zipfile.ZipFile(str(path))
    sections = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n))
    texts = []
    for n in sections:
        raw = z.read(n).decode("utf-8", "ignore")
        raw = re.sub(r"<[^>]+>", " ", raw)
        texts.append(raw)
    text = _clean_text(re.sub(r"\s+", " ", " ".join(texts)))
    if len(text) < 20:
        return []
    return [Document(text=text, metadata=_scalar_meta(
        {"source": path.name, "file_type": "hwpx",
         "category": _category_of(path), "topic": _prefix_of(path.name)}))]


def _hwp5_extract(path: Path) -> str:
    """HWP 5.0(OLE) 본문 텍스트 추출 — olefile+zlib, 외부 의존성 없음."""
    import struct
    import zlib
    import olefile

    ole = olefile.OleFileIO(str(path))
    try:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack("<I", header[36:40])[0]
        compressed = bool(flags & 0x01)
        if flags & 0x02:  # 배포용(암호화) 문서는 미지원
            return ""
        secs = sorted(
            (e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
            key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
        out = []
        # 8 wchar(16바이트) 확장/인라인 컨트롤: 코드 1~23(단, 10/13 제외)
        for entry in secs:
            data = ole.openstream(entry).read()
            if compressed:
                data = zlib.decompress(data, -15)
            i, L = 0, len(data)
            while i + 4 <= L:
                h = struct.unpack("<I", data[i:i + 4])[0]
                i += 4
                tag = h & 0x3FF
                size = (h >> 20) & 0xFFF
                if size == 0xFFF:
                    size = struct.unpack("<I", data[i:i + 4])[0]
                    i += 4
                payload = data[i:i + size]
                i += size
                if tag != 67:  # HWPTAG_PARA_TEXT
                    continue
                buf, j, n = [], 0, len(payload)
                while j + 2 <= n:
                    c = payload[j] | (payload[j + 1] << 8)
                    j += 2
                    if c >= 32:
                        buf.append(chr(c))
                    elif c in (10, 13):
                        buf.append("\n")
                    elif 1 <= c <= 23:
                        j += 14  # 나머지 7개 wchar 스킵
                out.append("".join(buf))
        return "\n".join(out)
    finally:
        ole.close()


def _load_hwp(path: Path):
    """HWP 5.0 본문 추출(olefile 기반). 실패 시 빈 리스트."""
    from llama_index.core import Document

    try:
        text = _clean_text(_hwp5_extract(path))
    except Exception as e:
        print(f"[hwp] 추출 실패({e}), 스킵: {path.name}")
        return []
    if len(text) < 20:
        print(f"[hwp] 텍스트 부족, 스킵: {path.name}")
        return []
    return [Document(text=text, metadata=_scalar_meta(
        {"source": path.name, "file_type": "hwp",
         "category": _category_of(path), "topic": _prefix_of(path.name)}))]


# ---------------------------------------------------------------- xlsx (coaching)
def _col_index(labels, pred):
    for i, l in enumerate(labels):
        if pred(l):
            return i
    return None


def _load_coaching_xlsx(path: Path):
    """집중상담 자동추천문장 xlsx → 행 단위 Document (수정 후 문장 + 조건 컨텍스트)."""
    import openpyxl
    from llama_index.core import Document

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 3:
        return []
    labels = [str(c).strip() if c is not None else "" for c in rows[1]]  # row1 = 한글 라벨

    i_field = _col_index(labels, lambda l: l == "분야")
    i_after = _col_index(labels, lambda l: "수정 후" in l)
    i_before = _col_index(labels, lambda l: "수정 전" in l)
    i_type = (i_field - 1) if i_field else None  # 분야 바로 왼쪽 = 유형(권장/지식/경고/예방)
    i_conds = [i for i, l in enumerate(labels) if l.startswith("대상자")]

    domain = "운동" if "운동" in path.name else ("영양" if "영양" in path.name else "건강")
    docs = []
    for r in rows[2:]:
        def cell(idx):
            if idx is None or idx >= len(r) or r[idx] is None:
                return ""
            return str(r[idx]).strip()

        sentence = cell(i_after) or cell(i_before)
        if len(sentence) < 5:
            continue
        field = cell(i_field)
        typ = cell(i_type)
        conds = [c for c in (cell(i) for i in i_conds) if c]
        sn = str(r[0]).strip() if r and r[0] is not None else ""

        header = f"[{domain} 집중상담"
        if typ:
            header += f"·{typ}"
        header += "]"
        ctx = []
        if field:
            ctx.append(f"분야: {field}")
        if conds:
            ctx.append("대상자 상태: " + ", ".join(conds))
        text = header + ("\n" + " | ".join(ctx) if ctx else "") + "\n문장: " + sentence

        docs.append(Document(text=text, metadata=_scalar_meta(
            {"source": path.name, "file_type": "xlsx-coaching", "domain": domain,
             "category": _category_of(path), "sentence_sn": sn,
             "sem_type": typ, "field": field,
             "conditions": ", ".join(conds) if conds else None,
             "confidential": True})))
    return docs


def _load_met_xlsx(path: Path):
    """운동종목 MET DB → 행 단위 Document (운동명 + METS + 부위)."""
    import openpyxl
    from llama_index.core import Document

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    docs = []
    for r in rows[2:]:
        vals = [str(c).strip() if c is not None else "" for c in r]
        if len(vals) < 5:
            vals += [""] * (5 - len(vals))
        mets, aerobic, strength, part = vals[1], vals[2], vals[3], vals[4]
        activity = aerobic or strength
        if not activity or not mets:
            continue
        kind = "유산소" if aerobic else "근력"
        parts = []
        parts.append(f"운동종목: {activity}")
        parts.append(f"운동강도(METs): {mets}")
        parts.append(f"유형: {kind}")
        if part:
            parts.append(f"부위: {part}")
        text = "[운동 MET DB] " + " | ".join(parts)
        docs.append(Document(text=text, metadata=_scalar_meta(
            {"source": path.name, "file_type": "xlsx-met", "activity": activity,
             "mets": mets, "kind": kind, "body_part": part or None,
             "category": _category_of(path), "confidential": True})))
    return docs


# ---------------------------------------------------------------- 수집
def _fingerprint(paths, tag: str) -> str:
    h = hashlib.sha256(tag.encode())
    for p in sorted(paths):
        st = p.stat()
        h.update(str(p).encode()); h.update(str(st.st_size).encode()); h.update(str(st.st_mtime_ns).encode())
    return h.hexdigest()


def _guideline_paths():
    out = []
    for p in sorted(SOURCE_DIR.rglob("*")):
        if not p.is_file():
            continue
        suf = p.suffix.lower()
        if suf not in (".pdf", ".hwpx", ".hwp"):
            continue
        if any(s in p.name for s in EXCLUDE_SUBSTR):
            continue
        out.append(p)
    return out


def _coaching_paths():
    out = []
    for p in sorted(SOURCE_DIR.rglob("*.xlsx")):
        if COACHING_SENTENCE_SUBSTR in p.name or MET_DB_SUBSTR in p.name:
            out.append(p)
    return out


def _collect_guideline_docs():
    docs, seen = [], {}
    for p in _guideline_paths():
        suf = p.suffix.lower()
        digest = hashlib.md5(p.read_bytes()).hexdigest()
        if digest in seen:
            print(f"[skip-dup] {p.name}  == {seen[digest]}")
            continue
        seen[digest] = p.name
        if suf == ".pdf":
            d = _load_ocr_sidecar(p) or _load_pdf(p)
        elif suf == ".hwpx":
            d = _load_hwpx(p)
        else:
            d = _load_hwp(p)
        print(f"[load] {p.name}: {len(d)} page-docs ({suf})")
        docs.extend(d)
    return docs


def _collect_coaching_docs():
    docs = []
    for p in _coaching_paths():
        d = _load_met_xlsx(p) if MET_DB_SUBSTR in p.name else _load_coaching_xlsx(p)
        print(f"[load] {p.name}: {len(d)} row-docs")
        docs.extend(d)
    return docs


# ---------------------------------------------------------------- 빌드
def _build(collection_name, documents, paths, tag, force, split):
    from llama_index.core import Settings, StorageContext, VectorStoreIndex
    from llama_index.core.node_parser import SentenceSplitter
    from llama_index.vector_stores.chroma import ChromaVectorStore
    from app.db.vector_store import get_chroma_client
    from app.rag.embedding import get_embed_model

    if not documents:
        print(f"[{collection_name}] 문서 없음, 스킵")
        return 0

    client = get_chroma_client()
    fp = _fingerprint(paths, tag)
    if not force:
        try:
            col = client.get_collection(collection_name)
            if (col.metadata or {}).get("fingerprint") == fp and col.count() > 0:
                print(f"[{collection_name}] 이미 최신({col.count()}). 스킵")
                return 0
        except Exception:
            pass
    try:
        client.delete_collection(collection_name)
    except Exception:
        pass
    col = client.create_collection(collection_name, metadata={"hnsw:space": "cosine", "fingerprint": fp})

    embed_model = get_embed_model()
    Settings.embed_model = embed_model
    Settings.llm = None

    if split:
        parser = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
        nodes = parser.get_nodes_from_documents(documents)
    else:
        from llama_index.core.node_parser import SentenceSplitter as _S
        # 행 단위 문서는 분할 없이 그대로(큰 것만 안전 분할)
        parser = _S(chunk_size=1024, chunk_overlap=0)
        nodes = parser.get_nodes_from_documents(documents)

    for i, node in enumerate(nodes, start=1):
        node.metadata = _scalar_meta(node.metadata)
        src = node.metadata.get("source", "doc")
        pg = node.metadata.get("page", node.metadata.get("sentence_sn", "na"))
        node.id_ = f"{src}:p{pg}:c{i}"

    vs = ChromaVectorStore(chroma_collection=col)
    ctx = StorageContext.from_defaults(vector_store=vs)
    VectorStoreIndex(nodes, storage_context=ctx, embed_model=embed_model)
    print(f"[{collection_name}] 완료: {len(documents)} docs → {len(nodes)} chunks")
    return len(nodes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["guideline", "coaching"], default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if args.only in (None, "guideline"):
        docs = _collect_guideline_docs()
        _build(GUIDELINE_COLLECTION, docs, _guideline_paths(), "guideline-2차-v1", args.force, split=True)
    if args.only in (None, "coaching"):
        docs = _collect_coaching_docs()
        _build(COACHING_COLLECTION, docs, _coaching_paths(), "coaching-2차-v1", args.force, split=False)


if __name__ == "__main__":
    main()
