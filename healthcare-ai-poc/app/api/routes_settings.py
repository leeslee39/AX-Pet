from fastapi import APIRouter
from pydantic import BaseModel
from app.config import settings
from app.utils.prefetch import _store, _lock

router = APIRouter()


class OllamaUrlUpdate(BaseModel):
    base_url: str


@router.get("/")
def get_settings():
    return {
        "ollama_base_url": settings.ollama_base_url,
        "ollama_model": settings.ollama_model,
        "ollama_question_model": settings.ollama_question_model,
    }


@router.patch("/ollama-url")
def update_ollama_url(body: OllamaUrlUpdate):
    settings.ollama_base_url = body.base_url
    return {"ollama_base_url": settings.ollama_base_url}


@router.get("/prefetch-queue")
def get_prefetch_queue():
    with _lock:
        return {
            "count": len(_store),
            "queue": {
                user_id: text[:80] + "..." if len(text) > 80 else text
                for user_id, text in _store.items()
            },
        }
