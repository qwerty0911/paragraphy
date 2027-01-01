"""채점 워커: 큐에서 작업을 꺼내 채점하고, 진행 이벤트를 작업별 스트림에 쌓는다.

한 작업의 처리 순서

1. 시도 횟수를 올린다. ``GRADING_MAX_ATTEMPTS``를 넘으면 실패로 끝내고 dead letter로 보낸다
   (같은 작업이 워커를 계속 죽이는 경우를 끊는다).
2. 상태를 running으로 바꾸고 ``started`` 이벤트를 낸다. 대기 시간도 함께 알린다.
3. 큐에 넣을 때 만든 ``ai_requests`` 행에 사용량을 기록하면서 채점 그래프를 스트리밍한다.
   ``GRADING_JOB_TIMEOUT_SECONDS``를 넘으면 멈추고 실패로 끝낸다(멈춘 작업이 슬롯을 계속
   차지하지 않게).
4. 결과를 DB에 저장하고 ``result`` 이벤트를 낸 뒤 ack한다.

LLM 호출 자체의 일시 오류는 그래프 안에서 이미 재시도한다(``agent.retry``). 여기까지 올라온
예외는 다시 해도 같은 결과일 가능성이 높아서, 재시도하지 않고 ``error`` 이벤트로 끝낸다.
ack 전에 워커 프로세스가 죽으면 작업은 큐에 남고, 다른 워커가 일정 시간 뒤 회수한다.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from collections.abc import AsyncIterator, Callable
from uuid import UUID

from agent.facade import GradingEvent, stream_grading
from shared.schema.analysis import AnalysisRequest, AnalysisResult

from backend.errors import GRADING_FAILED, UserFacingError, public_detail
from backend.services import ai_usage
from backend.services.grading import load_grading_request, save_grading_new_session
from backend.services.grading_cache import cache_key, get_cache, is_cacheable
from backend.services.grading_queue import Delivery, GradingQueue

logger = logging.getLogger(__name__)

GradingRunner = Callable[[AnalysisRequest], AsyncIterator[GradingEvent]]

# 테스트에서 가짜 채점으로 바꿔 끼울 수 있게 모듈 변수로 둔다.
run_grading: GradingRunner = stream_grading


def max_attempts() -> int:
    return int(os.getenv("GRADING_MAX_ATTEMPTS", "3"))


def job_timeout_seconds() -> float:
    """채점 한 건의 제한 시간. ``GRADING_CLAIM_IDLE_MS``(기본 5분)보다 짧아야 한다.

    더 길면 아직 돌고 있는 작업을 다른 워커가 멈춘 작업으로 보고 가져가 두 번 채점한다.
    """
    return float(os.getenv("GRADING_JOB_TIMEOUT_SECONDS", "240"))


async def process(queue: GradingQueue, delivery: Delivery) -> None:
    job = delivery.job
    attempts = await queue.incr_attempts(job.job_id)
    if attempts > max_attempts():
        reason = f"{attempts - 1}번 시도했지만 끝내지 못했어요."
        await queue.set_state(job.job_id, status="failed", error=reason)
        await queue.publish(job.job_id, "error", {"status": 500, "detail": reason})
        await asyncio.to_thread(ai_usage.cancel_request, UUID(job.usage_request_id))
        await queue.dead_letter(delivery, reason)
        return

    await queue.set_state(job.job_id, status="running", started_at=str(time.time()))
    await queue.publish(
        job.job_id,
        "progress",
        {
            "stage": "started",
            "attempt": attempts,
            "waited_ms": round((time.time() - job.enqueued_at) * 1000),
        },
    )

    try:
        # 실패해도 LLM을 부르기 전이면 미터링이 요청 행을 지워 한도에서 빼 준다.
        async with ai_usage.track_existing_request(UUID(job.usage_request_id)):
            # DB 호출은 스레드에서: 루프를 막으면 같은 루프의 다른 작업·요청도 멈춘다.
            grading_request = await asyncio.to_thread(
                load_grading_request, UUID(job.session_id), UUID(job.answer_id)
            )
            if grading_request is None:
                raise UserFacingError("답안을 찾을 수 없어요. 삭제됐을 수 있어요.")
            cache = get_cache()
            key = cache_key(grading_request)
            try:
                result: AnalysisResult | None = await cache.get(key)
            except Exception:  # 캐시 장애가 채점을 막으면 안 된다
                logger.exception("채점 캐시 조회 실패")
                result = None
            if result is not None:
                await queue.publish(job.job_id, "progress", {"stage": "cache_hit"})
            else:
                try:
                    async with asyncio.timeout(job_timeout_seconds()):
                        result = await _grade(queue, job.job_id, grading_request)
                except TimeoutError as exc:
                    raise UserFacingError(
                        "응답이 너무 오래 걸려 멈췄어요. 잠시 후 다시 시도해 주세요."
                    ) from exc
                if result is not None and is_cacheable(result):
                    try:
                        await cache.set(key, result)
                    except Exception:
                        logger.exception("채점 캐시 저장 실패")
            if result is None:
                raise ValueError("채점 결과가 비어 있습니다.")
            saved = await asyncio.to_thread(
                save_grading_new_session, UUID(job.answer_id), result
            )

        await queue.set_state(job.job_id, status="done", result_id=str(saved.id))
        await queue.publish(job.job_id, "result", saved.model_dump(mode="json"))
    except Exception as exc:
        logger.exception("채점 작업 실패 (job=%s)", job.job_id)
        detail = public_detail(exc, GRADING_FAILED)
        await queue.set_state(job.job_id, status="failed", error=detail[:500])
        await queue.publish(job.job_id, "error", {"status": 500, "detail": detail})
    await queue.ack(delivery)


async def _grade(
    queue: GradingQueue, job_id: str, grading_request: AnalysisRequest
) -> AnalysisResult | None:
    """채점 그래프를 돌리며 진행 이벤트를 낸다."""
    result: AnalysisResult | None = None
    async for kind, payload in run_grading(grading_request):
        if kind == "stage":
            await queue.publish(job_id, "progress", {"stage": payload})
        elif kind == "replica":
            done, total = payload
            await queue.publish(
                job_id, "progress", {"stage": "grading", "done": done, "total": total}
            )
        elif kind == "grammar":
            await queue.publish(job_id, "grammar", payload.model_dump(mode="json"))
        elif kind == "result":
            result = payload
    return result


async def run_worker(
    queue: GradingQueue,
    stop: asyncio.Event,
    *,
    concurrency: int | None = None,
    consumer: str | None = None,
) -> None:
    """``stop``이 설정될 때까지 작업을 꺼내 처리한다. 동시에 ``concurrency``건까지."""
    concurrency = concurrency or int(os.getenv("GRADING_WORKER_CONCURRENCY", "2"))
    consumer = consumer or f"{socket.gethostname()}-{os.getpid()}"
    slots = asyncio.Semaphore(concurrency)
    running: set[asyncio.Task[None]] = set()
    logger.info(
        "채점 워커 시작: queue=%s consumer=%s concurrency=%d",
        queue.name,
        consumer,
        concurrency,
    )

    async def handle(delivery: Delivery) -> None:
        try:
            await process(queue, delivery)
        finally:
            slots.release()

    while not stop.is_set():
        await slots.acquire()
        try:
            delivery = await queue.next_delivery(consumer, block_ms=2_000)
        except Exception:
            slots.release()
            logger.exception(
                "큐에서 작업을 꺼내지 못했습니다. 잠시 후 다시 시도합니다."
            )
            await asyncio.sleep(2)
            continue
        if delivery is None:
            slots.release()
            continue
        task = asyncio.create_task(handle(delivery))
        running.add(task)
        task.add_done_callback(running.discard)

    # 종료 신호를 받으면 처리 중인 작업은 끝까지 마친다(ack 전 종료 → 재처리 방지).
    if running:
        await asyncio.gather(*running, return_exceptions=True)
