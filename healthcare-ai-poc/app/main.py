import os
import time
import logging

# 프로세스 타임존을 KST로 고정 — date.today()/datetime.now() 등이 KST를 반영한다.
os.environ["TZ"] = "Asia/Seoul"
time.tzset()

# app 로거를 stderr(→ journalctl)로 INFO 레벨 출력. 시끄러운 라이브러리는 WARNING으로 억제.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
for _noisy in ("httpx", "httpcore", "urllib3", "sentence_transformers", "llama_index", "chromadb"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from app.api.deps import require_admin
from app.config import settings
from app.db.sql_store import init_db
from app.scheduler.triggers import start_scheduler, stop_scheduler
from app.api import routes_user, routes_chat, routes_coach, routes_settings, routes_pghd, routes_goals, routes_diet, routes_game


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler()
    yield
    stop_scheduler()


# 운영 서버(API_DOCS=false)에서는 API 설명서를 감춘다 — 엔드포인트 목록이 그대로 드러나지 않게
app = FastAPI(title="AI 신체활동 증진 서비스", version="0.1.0", lifespan=lifespan,
              docs_url="/docs" if settings.api_docs else None,
              redoc_url="/redoc" if settings.api_docs else None,
              openapi_url="/openapi.json" if settings.api_docs else None)

app.include_router(routes_user.router, prefix="/api/users", tags=["users"])
app.include_router(routes_chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(routes_coach.router, prefix="/api/coach", tags=["coach"])
# LLM 주소 변경·프리패치 대기열은 관리자만 (인증 없이 열려 있으면 누구나 LLM 주소를 자기 서버로 바꿀 수 있다)
app.include_router(routes_settings.router, prefix="/api/settings", tags=["settings"],
                   dependencies=[Depends(require_admin)])
app.include_router(routes_pghd.router, prefix="/api/pghd", tags=["pghd"])
app.include_router(routes_goals.router, prefix="/api/goals", tags=["goals"])
app.include_router(routes_diet.router, prefix="/api/diet", tags=["diet"])
app.include_router(routes_game.router, prefix="/api/game", tags=["game"])


@app.get("/health")
def health():
    return {"status": "ok"}
