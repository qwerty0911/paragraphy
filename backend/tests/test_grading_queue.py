"""비동기 채점 큐 테스트.

1. 메모리 큐(REDIS_URL 없음): API → 큐 → (API 안의) 워커 → 이벤트 SSE까지 한 번에.
2. 실제 Redis Streams: 컨슈머 그룹 배달, ack, 멈춘 작업 회수(XAUTOCLAIM), dead letter.
   ``redis-server``가 있거나 ``REDIS_TEST_URL``(빈 테스트용 Redis)이 있을 때만 돈다.
"""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from uuid import UUID

import pytest
from sqlmodel import Session, select
from test_grading_stream import _auth, failing_stream, fake_stream

from backend.orm.models import AIRequests
from backend.orm.session import db_engine
from backend.services import ai_usage, grading_worker
from backend.services.grading_cache import MemoryGradingCache
from backend.services.grading_queue import GradingJob, RedisStreamsQueue

CACHE = MemoryGradingCache(ttl=60)


def _parse_sse(text: str) -> list[tuple[str, str, dict]]:
    """(id, event, data) 목록. retry·keepalive 블록은 건너뛴다."""
    import json

    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if ": " in line
        )
        if "event" in fields:
            events.append((fields["id"], fields["event"], json.loads(fields["data"])))
    return events


@pytest.fixture
def answer(client):
    from backend import security

    security.signup_limiter.reset()
    token = client.post("/auth/guest").json()["access_token"]
    problem_id = client.get("/problems/", headers=_auth(token)).json()[0]["id"]
    session_id = client.post(
        "/sessions/", json={"problem_id": problem_id}, headers=_auth(token)
    ).json()["id"]
    answer_id = client.post(
        f"/sessions/{session_id}/answers",
        json={"user_answer": "제 답안입니다.", "status": "submitted"},
        headers=_auth(token),
    ).json()["answer_id"]
    user_id = client.get("/auth/me", headers=_auth(token)).json()["id"]
    return {
        "token": token,
        "user_id": user_id,
        "session_id": session_id,
        "answer_id": answer_id,
        "jobs_url": f"/sessions/{session_id}/answers/{answer_id}/grading/jobs",
    }


def _requests_of(user_id: str) -> list[AIRequests]:
    with Session(db_engine) as db:
        return list(
            db.exec(select(AIRequests).where(AIRequests.user_id == UUID(user_id))).all()
        )


# ---- 메모리 큐: API 전체 흐름 ------------------------------------------------------


def test_job_flow_queues_grades_and_streams(client, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    headers = _auth(answer["token"])

    accepted = client.post(answer["jobs_url"], headers=headers)
    assert accepted.status_code == 202
    body = accepted.json()
    assert body["status"] == "queued"
    job_id = body["job_id"]

    response = client.get(body["events_url"], headers=headers)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = _parse_sse(response.text)
    names = [name for _, name, _ in events]
    assert names == [
        "progress",  # queued
        "progress",  # started (워커가 꺼냄)
        "progress",  # input_checked
        "grammar",
        "progress",  # grading 1/1
        "progress",  # grading_done
        "result",
    ]
    assert events[0][2] == {"stage": "queued"}
    assert events[1][2]["stage"] == "started" and events[1][2]["attempt"] == 1
    result = events[-1][2]
    assert result["criteria_scores"][0]["score"] == 4

    status = client.get(f"/grading/jobs/{job_id}", headers=headers).json()
    assert status["status"] == "done" and status["result_id"] == result["id"]

    # 큐에 넣을 때 만든 행 하나에 워커의 LLM 사용량이 채워진다.
    [request] = _requests_of(answer["user_id"])
    assert request.feature == "grading" and request.status == "ok"
    assert request.input_tokens == 500 and request.llm_call_count == 1

    # Last-Event-ID로 다시 붙으면 그 뒤 이벤트만 받는다.
    resumed = client.get(
        body["events_url"], headers={**headers, "Last-Event-ID": events[3][0]}
    )
    assert [e[1] for e in _parse_sse(resumed.text)] == names[4:]


def test_same_answer_is_served_from_cache(client, answer, monkeypatch):
    """같은 답안을 다시 채점하면 LLM 없이 캐시에서 바로 돌려준다."""
    from backend.services import grading_cache

    monkeypatch.setattr(grading_cache, "get_cache", lambda: CACHE)
    monkeypatch.setattr(grading_worker, "get_cache", lambda: CACHE)
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    headers = _auth(answer["token"])

    first = client.post(answer["jobs_url"], headers=headers).json()
    first_events = _parse_sse(client.get(first["events_url"], headers=headers).text)
    second = client.post(answer["jobs_url"], headers=headers).json()
    second_events = _parse_sse(client.get(second["events_url"], headers=headers).text)

    assert ("progress", {"stage": "cache_hit"}) not in [e[1:] for e in first_events]
    assert [e[1] for e in second_events] == [
        "progress",
        "progress",
        "progress",
        "result",
    ]
    assert second_events[2][2] == {"stage": "cache_hit"}
    assert (
        second_events[-1][2]["criteria_scores"]
        == first_events[-1][2]["criteria_scores"]
    )
    # 두 번째는 LLM 호출 0번, 토큰 0으로 기록된다.
    rows = sorted(_requests_of(answer["user_id"]), key=lambda r: r.created_at)
    assert [r.llm_call_count for r in rows] == [1, 0]
    assert rows[1].status == "ok" and rows[1].input_tokens == 0


def test_failed_spelling_check_is_not_cached(client, answer, monkeypatch):
    """맞춤법 서버가 잠깐 죽었을 때의 빈 결과를 복구된 뒤에도 돌려주면 안 된다."""
    from backend.services import grading_cache

    cache = MemoryGradingCache(ttl=60)
    monkeypatch.setattr(grading_worker, "get_cache", lambda: cache)
    monkeypatch.setattr(grading_cache, "spelling_configured", lambda: True)
    down = True

    async def stream(request):
        async for kind, payload in fake_stream(request):
            if kind == "result" and down:
                grammar = payload.grammar_result.model_copy(update={"failed": True})
                payload = payload.model_copy(update={"grammar_result": grammar})
            yield kind, payload

    monkeypatch.setattr(grading_worker, "run_grading", stream)
    headers = _auth(answer["token"])

    def grade() -> tuple[list[dict], dict]:
        job = client.post(answer["jobs_url"], headers=headers).json()
        events = _parse_sse(client.get(job["events_url"], headers=headers).text)
        return [data for _, _, data in events], events[-1][2]

    _, result = grade()
    assert result["grammar_result"]["failed"] is True
    down = False
    events, result = grade()
    assert {"stage": "cache_hit"} not in events
    assert result["grammar_result"]["failed"] is False
    events, _ = grade()  # 정상 결과는 캐시된다
    assert {"stage": "cache_hit"} in events


def test_stuck_grading_times_out(client, answer, monkeypatch):
    """응답이 멈춘 채점이 워커 슬롯을 계속 차지하지 않는다."""

    async def stuck(_request):
        yield "stage", "input_checked"
        await asyncio.sleep(60)

    monkeypatch.setenv("GRADING_JOB_TIMEOUT_SECONDS", "0.2")
    monkeypatch.setattr(grading_worker, "run_grading", stuck)
    headers = _auth(answer["token"])
    started = time.perf_counter()
    job = client.post(answer["jobs_url"], headers=headers).json()
    events = _parse_sse(client.get(job["events_url"], headers=headers).text)
    assert time.perf_counter() - started < 10
    assert events[-1][1] == "error" and "오래 걸려" in events[-1][2]["detail"]
    status = client.get(f"/grading/jobs/{job['job_id']}", headers=headers).json()
    assert status["status"] == "failed"

    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    job = client.post(answer["jobs_url"], headers=headers).json()
    events = _parse_sse(client.get(job["events_url"], headers=headers).text)
    assert events[-1][1] == "result"


def test_other_user_cannot_see_job(client, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    job_id = client.post(answer["jobs_url"], headers=_auth(answer["token"])).json()[
        "job_id"
    ]
    other = client.post("/auth/guest").json()["access_token"]
    assert (
        client.get(f"/grading/jobs/{job_id}", headers=_auth(other)).status_code == 404
    )
    events = client.get(f"/grading/jobs/{job_id}/events", headers=_auth(other))
    assert events.status_code == 404
    # 남은 이벤트를 비워 둔다.
    client.get(f"/grading/jobs/{job_id}/events", headers=_auth(answer["token"]))


def test_failed_job_emits_error_and_refunds_quota(client, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", failing_stream)
    headers = _auth(answer["token"])
    body = client.post(answer["jobs_url"], headers=headers).json()
    events = _parse_sse(client.get(body["events_url"], headers=headers).text)
    assert events[-1][1] == "error" and "차단" in events[-1][2]["detail"]
    status = client.get(f"/grading/jobs/{body['job_id']}", headers=headers).json()
    assert status["status"] == "failed"
    # LLM을 부르기 전에 실패했으니 한도에서 빠진다.
    assert _requests_of(answer["user_id"]) == []


def test_enqueue_checks_quota_and_answer(client, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "1")
    headers = _auth(answer["token"])
    first = client.post(answer["jobs_url"], headers=headers)
    assert first.status_code == 202
    # 대기 중인 작업도 한도에 잡힌다.
    blocked = client.post(answer["jobs_url"], headers=headers)
    assert blocked.status_code == 429 and "retry-after" in blocked.headers
    client.get(first.json()["events_url"], headers=headers)

    missing = (
        f"/sessions/{answer['session_id']}/answers/"
        "00000000-0000-0000-0000-000000000000/grading/jobs"
    )
    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "15")
    assert client.post(missing, headers=headers).status_code == 404


# ---- 실제 Redis Streams ---------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def redis_url():
    url = os.getenv("REDIS_TEST_URL")
    if url:
        yield url
        return
    binary = shutil.which("redis-server")
    if binary is None:
        pytest.skip("redis-server도 REDIS_TEST_URL도 없어 Redis 테스트를 건너뜁니다.")
    port = _free_port()
    proc = subprocess.Popen(
        [binary, "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
    )
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    yield f"redis://127.0.0.1:{port}/0"
    proc.terminate()
    proc.wait(timeout=5)


def _queued_job(answer) -> GradingJob:
    with Session(db_engine) as db:
        request = ai_usage.start_request(
            db, UUID(answer["user_id"]), "grading", status="queued"
        )
    return GradingJob(
        job_id=f"test-{request.id.hex}",
        user_id=answer["user_id"],
        session_id=answer["session_id"],
        answer_id=answer["answer_id"],
        usage_request_id=str(request.id),
    )


async def _drain(queue, job_id: str) -> list[str]:
    return [e.event async for e in queue.events(job_id, block_ms=1_000) if e]


def test_redis_socket_timeout_outlasts_blocking_reads(redis_url):
    """redis-py 기본 socket_timeout(5초)이면 15초 XREAD BLOCK이 끊긴다."""
    from backend.services.grading_queue import EVENTS_BLOCK_MS

    queue = RedisStreamsQueue(redis_url)
    timeout = queue.redis.connection_pool.connection_kwargs["socket_timeout"]
    assert timeout > EVENTS_BLOCK_MS / 1000


def test_redis_worker_processes_and_acks(redis_url, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    job = _queued_job(answer)

    async def scenario():
        queue = RedisStreamsQueue(redis_url)
        await queue.redis.flushdb()
        await queue.set_state(job.job_id, status="queued", user_id=job.user_id)
        await queue.enqueue(job)

        delivery = await queue.next_delivery("worker-a", block_ms=1_000)
        assert delivery is not None and delivery.job == job
        await grading_worker.process(queue, delivery)

        names = await _drain(queue, job.job_id)
        state = await queue.get_state(job.job_id)
        pending = await queue.redis.xpending(queue.jobs_key, "graders")
        await queue.close()
        return names, state, pending

    names, state, pending = asyncio.run(scenario())
    assert names[0] == "progress" and names[-1] == "result"
    assert state["status"] == "done" and state["attempts"] == "1"
    assert pending["pending"] == 0  # ack됨
    [request] = _requests_of(answer["user_id"])
    assert request.status == "ok" and request.input_tokens == 500


def test_redis_reclaims_stalled_job(redis_url, answer, monkeypatch):
    """worker-a가 꺼낸 뒤 죽으면(ack 없음) worker-b가 XAUTOCLAIM으로 가져간다."""
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    job = _queued_job(answer)

    async def scenario():
        queue = RedisStreamsQueue(redis_url, claim_idle_ms=50)
        await queue.redis.flushdb()
        await queue.enqueue(job)
        first = await queue.next_delivery("worker-a", block_ms=1_000)
        await queue.incr_attempts(job.job_id)  # worker-a가 시작만 하고 죽음
        assert await queue.next_delivery("worker-b", block_ms=10) is None
        await asyncio.sleep(0.1)
        second = await queue.next_delivery("worker-b", block_ms=1_000)
        assert second is not None and second.message_id == first.message_id
        await grading_worker.process(queue, second)
        state = await queue.get_state(job.job_id)
        await queue.close()
        return state

    state = asyncio.run(scenario())
    assert state["status"] == "done" and state["attempts"] == "2"


def test_redis_dead_letters_after_max_attempts(redis_url, answer, monkeypatch):
    monkeypatch.setattr(grading_worker, "run_grading", fake_stream)
    monkeypatch.setenv("GRADING_MAX_ATTEMPTS", "1")
    job = _queued_job(answer)

    async def scenario():
        queue = RedisStreamsQueue(redis_url)
        await queue.redis.flushdb()
        await queue.set_state(job.job_id, attempts="1")  # 이미 한 번 시도함
        await queue.enqueue(job)
        delivery = await queue.next_delivery("worker-a", block_ms=1_000)
        await grading_worker.process(queue, delivery)
        names = await _drain(queue, job.job_id)
        dead = await queue.redis.xrange(queue.dead_key)
        pending = await queue.redis.xpending(queue.jobs_key, "graders")
        await queue.close()
        return names, dead, pending

    names, dead, pending = asyncio.run(scenario())
    assert names == ["error"]
    assert len(dead) == 1 and dead[0][1]["job_id"] == job.job_id
    assert pending["pending"] == 0
    assert _requests_of(answer["user_id"]) == []  # 한도 환불


def test_redis_stats_reports_waiting_in_flight_and_dead(redis_url, answer):
    """관리자 화면용: 대기(lag) / 처리 중(pending) / dead letter 수."""

    async def scenario():
        queue = RedisStreamsQueue(redis_url)
        await queue.redis.flushdb()
        queue._group_ready = False
        empty = await queue.stats()
        jobs = [_queued_job(answer) for _ in range(3)]
        for job in jobs:
            await queue.enqueue(job)
        taken = await queue.next_delivery("worker-a", block_ms=1_000)
        dead = await queue.next_delivery("worker-a", block_ms=1_000)
        await queue.dead_letter(dead, "boom")
        stats = await queue.stats()
        await queue.close()
        return empty, taken, stats

    empty, taken, stats = asyncio.run(scenario())
    assert (empty.waiting, empty.in_flight, empty.dead) == (0, 0, 0)
    assert taken is not None
    assert stats.waiting == 1  # 아직 아무도 안 가져감
    assert stats.in_flight == 1  # worker-a가 가져가고 ack 전
    assert stats.dead == 1 and stats.recent_dead[0]["reason"] == "boom"
    assert [c["name"] for c in stats.consumers] == ["worker-a"]
