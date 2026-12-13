from app.rag.index import get_persona_index


def query_persona(user_id: str, query: str = "전체 페르소나 요약") -> str:
    index = get_persona_index()
    engine = index.as_query_engine(similarity_top_k=3)
    response = engine.query(f"user_id:{user_id} — {query}")
    return str(response)
