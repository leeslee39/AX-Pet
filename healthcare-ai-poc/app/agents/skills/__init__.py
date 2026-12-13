"""스킬 모듈 — read 도구(pghd/gps/rag/coaching) 구현 모음.

반복 도구 루프(ReAct)는 app.agents.react 로 이전됨
(LangGraph ToolNode + tools_condition 조건부 엣지). 기존의 raw httpx 기반
gather_context_react / decide_and_run_skills 는 그쪽으로 대체되어 제거됨.
"""
from app.agents.skills import pghd_skill, gps_skill, rag_skill, coaching_skill
from app.agents.skills.base import SkillResult

SKILL_REGISTRY = {
    "pghd": pghd_skill,
    "gps": gps_skill,
    "rag": rag_skill,
    "coaching": coaching_skill,
}
