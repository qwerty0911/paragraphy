import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import dotenv
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from shared.errors import AgentError, InputBlockedError
from sqlmodel import Session

from backend.environment import app_env, production_warnings
from backend.misc.db_loader import load_problem
from backend.orm.session import DATABASE_URL, create_db_and_table, db_engine
from backend.routers import (
    admin,
    auth,
    grading_jobs,
    problems,
    results,
    sessions,
    skill_reports,
    usage,
    webhook_listner,
)
from backend.services.grading_queue import get_queue, worker_runs_in_api
from backend.services.grading_worker import run_worker
from backend.services.weekly_report_scheduler import run_weekly_report_scheduler

dotenv.load_dotenv()

logger = logging.getLogger(__name__)

CORS_ORIGIN = os.getenv(
    "CORS_ORIGIN", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")
CORS_ORIGIN = [origin.strip() for origin in CORS_ORIGIN if origin.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    for message in production_warnings(DATABASE_URL):
        logger.warning("[APP_ENV=%s] %s", app_env(), message)
    # 1) 스키마를 Alembic 최신 리비전으로 맞추고
    # 2) essay_problems 폴더의 기본 문제를 '없으면 넣기'로 시드한다(중복 없음).
    create_db_and_table()
    with Session(db_engine) as session:
        load_problem(session)

    stop_event = asyncio.Event()
    scheduler_task = asyncio.create_task(run_weekly_report_scheduler(stop_event))
    # 3) 채점 워커: Redis가 없으면(메모리 큐) API 프로세스 안에서 돌린다.
    #    Redis를 쓰면 보통 별도 worker 컨테이너가 맡는다(GRADING_WORKER_IN_API로 겸할 수 있음).
    worker_stop = asyncio.Event()
    worker_task = (
        asyncio.create_task(run_worker(get_queue(), worker_stop))
        if worker_runs_in_api()
        else None
    )
    try:
        yield
    finally:
        stop_event.set()
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        worker_stop.set()
        if worker_task is not None:
            try:
                await asyncio.wait_for(worker_task, timeout=10)
            except TimeoutError:
                worker_task.cancel()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGIN,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(InputBlockedError)
async def input_blocked(_request: Request, exc: InputBlockedError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(AgentError)
async def agent_failed(request: Request, exc: AgentError) -> JSONResponse:
    # 예외 문구에는 모델·서버 내부 정보가 섞일 수 있어 로그에만 남긴다.
    logger.error("AI 요청 실패 (%s): %s", request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "AI가 응답을 만들지 못했어요. 잠시 후 다시 시도해 주세요."},
    )


app.include_router(auth.router)
app.include_router(problems.router)
app.include_router(sessions.router)
app.include_router(grading_jobs.router)
app.include_router(results.router)
app.include_router(skill_reports.router)
app.include_router(usage.router)
app.include_router(admin.router)
app.include_router(webhook_listner.router)


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[1]
    uvicorn.run(
        "server:app",
        reload=True,
        reload_dirs=[
            str(project_root / "backend"),
            str(project_root / "agent"),
            str(project_root / "shared"),
        ],
    )
