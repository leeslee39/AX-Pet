"""RAG 읽기 스킬 — 운동·건강 가이드라인 문서 검색."""
from app.agents.skills.base import SkillResult

name = "rag"
description = "운동·건강 가이드라인 문서에서 관련 내용 검색"


def run(user_id: str, query: str = "", **kwargs) -> SkillResult:
    if not query:
        return SkillResult(name=name, content="검색어 없음")
    try:
        from app.rag.doc_query import query_guidelines
        result = query_guidelines(query)
        return SkillResult(name=name, content=result)
    except Exception as e:
        return SkillResult(name=name, content="", error=str(e))
