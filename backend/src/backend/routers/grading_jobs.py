"""비동기 채점 작업 API.

- ``POST /sessions/{sid}/answers/{aid}/grading/jobs``: 작업을 큐에 넣고 바로 202.
- ``GET  /grading/jobs/{job_id}``: 작업 상태(queued/running/done/failed).
- ``GET  /grading/jobs/{job_id}/events``: 진행 이벤트 SSE. ``Last-Event-ID``로 이어 받기.

요청을 받은 프로세스가 채점을 끝까지 붙잡고 있지 않으므로, 채점이 몰려도 API는 바로
응답하고 워커 수만큼만 LLM을 동시에 부른다. 연결이 끊겨도 작업은 계속되고, 다시
접속하면 놓친 이벤트부터 받는다.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.depends import RequestDBDep, UserAnswerDBDep, UserUUIDDep
from backend.limits import ensure_gradable_length
from backend.routers.sessions import ValidSessionDep
from backend.services import ai_usage
from backend.services.grading import sse
from backend.services.grading_queue import GradingJob, get_queue

router = APIRouter(tags=["grading-jobs"])


class JobAccepted(BaseModel):
    job_id: str
    status: str
    events_url: str


class JobStatus(BaseModel):
    job_id: str
    status: str
    attempts: int
    result_id: str | None = None
    error: str | None = None


@router.post(
    "/sessions/{session_id}/answers/{answer_id}/grading/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAccepted,
)
async def enqueue_grading(
    session_id: UUID,
    answer_id: UUID,
    user_id: UserUUIDDep,
    session: ValidSessionDep,
    user_answer_db: UserAnswerDBDep,
    request_db: RequestDBDep,
) -> JobAccepted:
    # DB 호출은 스레드에서 한다. async 엔드포인트에서 바로 부르면 커넥션 풀이 바닥났을 때
    # 이벤트 루프 전체가 멈추고, 커넥션을 돌려줄 다른 요청도 진행하지 못한다.
    def check_answer_and_open_usage_row() -> UUID:
        try:
            answer = user_answer_db.get(answer_id)
            if not answer or answer.session_id != session.id:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, detail="Answer not found."
                )
            ensure_gradable_length(answer.user_answer)
            # 한도 확인 + queued 행. 대기 중인 작업도 한도에 잡힌다. 요청 세션을 그대로
            # 쓴다(새 세션을 열면 요청 하나가 커넥션 두 개를 잡는다).
            row = ai_usage.start_request(
                request_db, user_id, "grading", status="queued"
            )
            return row.id
        finally:
            request_db.close()  # Redis를 기다리는 동안 커넥션을 붙잡지 않는다

    usage_request_id = await asyncio.to_thread(check_answer_and_open_usage_row)

    queue = get_queue()
    job = GradingJob(
        job_id=uuid4().hex,
        user_id=str(user_id),
        session_id=str(session_id),
        answer_id=str(answer_id),
        usage_request_id=str(usage_request_id),
    )
    try:
        await queue.set_state(
            job.job_id,
            status="queued",
            user_id=job.user_id,
            answer_id=job.answer_id,
            attempts="0",
        )
        await queue.publish(job.job_id, "progress", {"stage": "queued"})
        await queue.enqueue(job)
    except Exception as exc:
        await asyncio.to_thread(ai_usage.cancel_request, usage_request_id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="채점 대기열에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
        ) from exc
    return JobAccepted(
        job_id=job.job_id,
        status="queued",
        events_url=f"/grading/jobs/{job.job_id}/events",
    )


async def _owned_state(job_id: str, user_id: UUID) -> dict[str, str]:
    state = await get_queue().get_state(job_id)
    # 남의 작업은 존재 여부도 알려 주지 않는다.
    if state is None or state.get("user_id") != str(user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return state


@router.get("/grading/jobs/{job_id}", response_model=JobStatus)
async def get_grading_job(job_id: str, user_id: UserUUIDDep) -> JobStatus:
    state = await _owned_state(job_id, user_id)
    return JobStatus(
        job_id=job_id,
        status=state.get("status", "queued"),
        attempts=int(state.get("attempts", "0")),
        result_id=state.get("result_id"),
        error=state.get("error"),
    )


@router.get("/grading/jobs/{job_id}/events")
async def grading_job_events(
    job_id: str,
    user_id: UserUUIDDep,
    request_db: RequestDBDep,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """진행 이벤트를 SSE로 흘린다. 이벤트마다 ``id:``가 붙어 재접속 시 이어 받는다."""
    await asyncio.to_thread(request_db.close)  # 인증에 쓴 커넥션을 붙잡지 않는다
    await _owned_state(job_id, user_id)
    queue = get_queue()

    async def stream() -> AsyncIterator[str]:
        # 재접속하면 브라우저가 3초 뒤 다시 붙도록 권한다.
        yield "retry: 3000\n\n"
        async for event in queue.events(job_id, after=last_event_id):
            if event is None:
                yield ": keepalive\n\n"  # 프록시가 유휴 연결을 끊지 않게
                continue
            yield f"id: {event.id}\n" + sse(event.event, event.data)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
