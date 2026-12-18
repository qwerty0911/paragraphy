"""채점 작업 큐.

API는 채점을 직접 돌리지 않고 작업을 큐에 넣은 뒤 바로 202를 돌려준다. 워커가 작업을
꺼내 채점하고, 진행 상황을 작업별 이벤트 스트림에 쌓는다. 브라우저는 그 이벤트를 SSE로
받는다.

큐는 ``GradingQueue`` 인터페이스 뒤에 숨겨 두었다.

- ``RedisStreamsQueue``: 운영용. Redis Streams + 컨슈머 그룹.
- ``MemoryQueue``: Redis 없이 돌릴 때(테스트, 단일 프로세스). 워커도 API 프로세스 안에서 돈다.

카프카로 바꿀 때는 같은 인터페이스로 구현체만 추가하면 된다. 대응 관계는
Stream = topic, 컨슈머 그룹 = consumer group, XACK = offset commit,
XAUTOCLAIM = 리밸런싱 후 재처리, 작업별 이벤트 스트림 = 작업 ID를 키로 한 이벤트 topic.

Redis 키 (접두사 ``paragraphy:grading``)

| 키 | 타입 | 내용 |
| --- | --- | --- |
| ``…:jobs`` | Stream | 대기 중인 작업. 컨슈머 그룹 ``graders`` |
| ``…:job:{id}`` | Hash | 작업 상태(queued/running/done/failed), 소유자, 시도 횟수 등 |
| ``…:events:{id}`` | Stream | 작업 하나의 진행 이벤트. SSE가 이 스트림을 읽는다 |
| ``…:dead`` | Stream | 최대 시도 횟수를 넘긴 작업(사람이 확인할 것) |
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any, Protocol

logger = logging.getLogger(__name__)

TERMINAL_EVENTS = {"result", "error"}
PREFIX = "paragraphy:grading"
GROUP = "graders"
# 작업 상태·이벤트는 하루 뒤 지운다. 결과 자체는 DB(analysis_results)에 있다.
STATE_TTL_SECONDS = 24 * 3600
# 끝난 작업의 이벤트는 재접속 여유만 두고 1시간 뒤 지운다.
FINISHED_TTL_SECONDS = 3600
# 이벤트를 기다리는 최대 시간. 지나면 keepalive를 보낸다(프록시 유휴 연결 끊김 방지).
EVENTS_BLOCK_MS = 15_000


@dataclass(frozen=True, slots=True)
class GradingJob:
    job_id: str
    user_id: str
    session_id: str
    answer_id: str
    # 큐에 넣을 때 만든 ai_requests 행. 워커가 같은 행에 사용량을 채운다.
    usage_request_id: str
    enqueued_at: float = field(default_factory=time.time)

    def to_fields(self) -> dict[str, str]:
        return {k: str(v) for k, v in asdict(self).items()}

    @classmethod
    def from_fields(cls, fields: dict[str, str]) -> GradingJob:
        return cls(
            job_id=fields["job_id"],
            user_id=fields["user_id"],
            session_id=fields["session_id"],
            answer_id=fields["answer_id"],
            usage_request_id=fields["usage_request_id"],
            enqueued_at=float(fields.get("enqueued_at") or time.time()),
        )


@dataclass(frozen=True, slots=True)
class Delivery:
    """워커가 받은 작업 1건. 처리 후 ``ack``해야 큐에서 빠진다."""

    message_id: str
    job: GradingJob


@dataclass(frozen=True, slots=True)
class JobEvent:
    id: str
    event: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class QueueStats:
    """관리자 화면용 큐 상태 스냅샷."""

    backend: str
    # 아직 어떤 워커도 가져가지 않은 작업 수. 알 수 없으면 None(Redis 6 등).
    waiting: int | None
    # 워커가 가져갔지만 아직 ack하지 않은 작업(처리 중 또는 워커가 죽어 회수 대기).
    in_flight: int
    dead: int
    consumers: list[dict[str, Any]] = field(default_factory=list)
    recent_dead: list[dict[str, str]] = field(default_factory=list)


class GradingQueue(Protocol):
    """채점 큐가 지켜야 할 계약. 구현체: Redis Streams, 메모리 (카프카도 가능)."""

    name: str

    async def enqueue(self, job: GradingJob) -> None: ...

    async def next_delivery(self, consumer: str, block_ms: int) -> Delivery | None: ...

    async def ack(self, delivery: Delivery) -> None: ...

    async def dead_letter(self, delivery: Delivery, reason: str) -> None: ...

    async def publish(self, job_id: str, event: str, data: dict[str, Any]) -> str: ...

    def events(
        self, job_id: str, after: str | None = None, *, block_ms: int = EVENTS_BLOCK_MS
    ) -> AsyncIterator[JobEvent | None]: ...

    async def set_state(self, job_id: str, **fields: str) -> None: ...

    async def get_state(self, job_id: str) -> dict[str, str] | None: ...

    async def incr_attempts(self, job_id: str) -> int: ...

    async def stats(self, *, recent_dead: int = 5) -> QueueStats: ...

    async def close(self) -> None: ...


# ---- Redis Streams -----------------------------------------------------------


class RedisStreamsQueue:
    name = "redis"

    def __init__(self, url: str, *, claim_idle_ms: int = 300_000) -> None:
        from redis.asyncio import Redis

        # redis-py 8은 소켓 읽기 제한(socket_timeout)이 기본 5초라, 그보다 오래 기다리는
        # XREAD BLOCK(이벤트 15초)이 TimeoutError로 끊긴다(부하 테스트에서 확인).
        # 가장 긴 BLOCK보다 넉넉하게 둔다.
        self.redis = Redis.from_url(
            url, decode_responses=True, socket_timeout=EVENTS_BLOCK_MS / 1000 + 15
        )
        self.jobs_key = f"{PREFIX}:jobs"
        self.dead_key = f"{PREFIX}:dead"
        # 워커가 죽어 ack하지 못한 작업을 이 시간(ms)이 지나면 다른 워커가 가져간다.
        # 채점은 보통 1분 안에 끝나므로 넉넉히 5분.
        self.claim_idle_ms = claim_idle_ms
        self._group_ready = False

    def _job_key(self, job_id: str) -> str:
        return f"{PREFIX}:job:{job_id}"

    def _events_key(self, job_id: str) -> str:
        return f"{PREFIX}:events:{job_id}"

    async def _ensure_group(self) -> None:
        if self._group_ready:
            return
        from redis.exceptions import ResponseError

        try:
            await self.redis.xgroup_create(self.jobs_key, GROUP, id="0", mkstream=True)
        except ResponseError as exc:  # 이미 있으면 BUSYGROUP
            if "BUSYGROUP" not in str(exc):
                raise
        self._group_ready = True

    async def enqueue(self, job: GradingJob) -> None:
        await self._ensure_group()
        await self.redis.xadd(self.jobs_key, job.to_fields(), maxlen=10_000)

    async def next_delivery(self, consumer: str, block_ms: int) -> Delivery | None:
        await self._ensure_group()
        # 1) 다른 워커가 가져갔다가 오래 ack하지 못한 작업(워커 장애)을 먼저 회수한다.
        # 응답 형식이 Redis 6.2(2개)와 7(3개)이 달라 인덱스로 꺼낸다.
        reply = await self.redis.xautoclaim(
            self.jobs_key, GROUP, consumer, self.claim_idle_ms, "0-0", count=1
        )
        claimed = [entry for entry in reply[1] if entry and entry[1]]
        if claimed:
            message_id, fields = claimed[0]
            logger.warning("멈춘 작업을 회수했습니다: %s", message_id)
            return Delivery(message_id, GradingJob.from_fields(fields))
        # 2) 새 작업을 기다린다.
        response = await self.redis.xreadgroup(
            GROUP, consumer, {self.jobs_key: ">"}, count=1, block=block_ms
        )
        if not response:
            return None
        _, messages = response[0]
        message_id, fields = messages[0]
        return Delivery(message_id, GradingJob.from_fields(fields))

    async def ack(self, delivery: Delivery) -> None:
        await self.redis.xack(self.jobs_key, GROUP, delivery.message_id)

    async def dead_letter(self, delivery: Delivery, reason: str) -> None:
        await self.redis.xadd(
            self.dead_key,
            {**delivery.job.to_fields(), "reason": reason[:500]},
            maxlen=1_000,
        )
        await self.ack(delivery)

    async def publish(self, job_id: str, event: str, data: dict[str, Any]) -> str:
        key = self._events_key(job_id)
        entry_id = await self.redis.xadd(
            key, {"event": event, "data": json.dumps(data, ensure_ascii=False)}
        )
        ttl = FINISHED_TTL_SECONDS if event in TERMINAL_EVENTS else STATE_TTL_SECONDS
        await self.redis.expire(key, ttl)
        return entry_id

    async def events(
        self, job_id: str, after: str | None = None, *, block_ms: int = EVENTS_BLOCK_MS
    ) -> AsyncIterator[JobEvent | None]:
        """이벤트를 처음(또는 ``after`` 다음)부터 읽는다. 대기 시간이 지나면 None(keepalive)."""
        key = self._events_key(job_id)
        last = after or "0-0"
        while True:
            response = await self.redis.xread({key: last}, count=50, block=block_ms)
            if not response:
                yield None
                continue
            for entry_id, fields in response[0][1]:
                last = entry_id
                event = JobEvent(entry_id, fields["event"], json.loads(fields["data"]))
                yield event
                if event.event in TERMINAL_EVENTS:
                    return

    async def set_state(self, job_id: str, **fields: str) -> None:
        key = self._job_key(job_id)
        await self.redis.hset(key, mapping=fields)
        await self.redis.expire(key, STATE_TTL_SECONDS)

    async def get_state(self, job_id: str) -> dict[str, str] | None:
        state = await self.redis.hgetall(self._job_key(job_id))
        return state or None

    async def incr_attempts(self, job_id: str) -> int:
        return int(await self.redis.hincrby(self._job_key(job_id), "attempts", 1))

    async def stats(self, *, recent_dead: int = 5) -> QueueStats:
        await self._ensure_group()
        groups = await self.redis.xinfo_groups(self.jobs_key)
        group = next((g for g in groups if g.get("name") == GROUP), {})
        consumers = await self.redis.xinfo_consumers(self.jobs_key, GROUP)
        dead = await self.redis.xlen(self.dead_key)
        dead_entries = await self.redis.xrevrange(self.dead_key, count=recent_dead)
        lag = group.get("lag")  # Redis 7+. 6.x에는 없다.
        return QueueStats(
            backend=self.name,
            waiting=int(lag) if lag is not None else None,
            in_flight=int(group.get("pending") or 0),
            dead=int(dead),
            consumers=[
                {
                    "name": c.get("name"),
                    "pending": int(c.get("pending") or 0),
                    "idle_ms": int(c.get("idle") or 0),
                }
                for c in consumers
            ],
            recent_dead=[
                {
                    "id": entry_id,
                    "job_id": fields.get("job_id", ""),
                    "user_id": fields.get("user_id", ""),
                    "reason": fields.get("reason", ""),
                }
                for entry_id, fields in dead_entries
            ],
        )

    async def close(self) -> None:
        await self.redis.aclose()


# ---- 메모리 (Redis 없이) --------------------------------------------------------


class MemoryQueue:
    """한 프로세스 안에서만 쓰는 큐. 재시작하면 대기 중인 작업은 사라진다."""

    name = "memory"

    def __init__(self) -> None:
        self._jobs: asyncio.Queue[Delivery] = asyncio.Queue()
        self._events: dict[str, list[JobEvent]] = {}
        self._changed: dict[str, asyncio.Event] = {}
        self._state: dict[str, dict[str, str]] = {}
        self.dead: list[tuple[GradingJob, str]] = []
        self._seq = 0

    def _next_id(self) -> str:
        self._seq += 1
        return f"{int(time.time() * 1000)}-{self._seq}"

    async def enqueue(self, job: GradingJob) -> None:
        await self._jobs.put(Delivery(self._next_id(), job))

    async def next_delivery(self, consumer: str, block_ms: int) -> Delivery | None:
        try:
            return await asyncio.wait_for(self._jobs.get(), timeout=block_ms / 1000)
        except TimeoutError:
            return None

    async def ack(self, delivery: Delivery) -> None:
        return None

    async def dead_letter(self, delivery: Delivery, reason: str) -> None:
        self.dead.append((delivery.job, reason))

    async def publish(self, job_id: str, event: str, data: dict[str, Any]) -> str:
        entry = JobEvent(self._next_id(), event, data)
        self._events.setdefault(job_id, []).append(entry)
        self._changed.setdefault(job_id, asyncio.Event()).set()
        return entry.id

    async def events(
        self, job_id: str, after: str | None = None, *, block_ms: int = EVENTS_BLOCK_MS
    ) -> AsyncIterator[JobEvent | None]:
        index = 0
        if after:
            ids = [e.id for e in self._events.get(job_id, [])]
            index = ids.index(after) + 1 if after in ids else 0
        while True:
            items = self._events.get(job_id, [])
            if index < len(items):
                event = items[index]
                index += 1
                yield event
                if event.event in TERMINAL_EVENTS:
                    return
                continue
            changed = self._changed.setdefault(job_id, asyncio.Event())
            changed.clear()
            try:
                await asyncio.wait_for(changed.wait(), timeout=block_ms / 1000)
            except TimeoutError:
                yield None

    async def set_state(self, job_id: str, **fields: str) -> None:
        self._state.setdefault(job_id, {}).update(fields)

    async def get_state(self, job_id: str) -> dict[str, str] | None:
        return dict(self._state[job_id]) if job_id in self._state else None

    async def incr_attempts(self, job_id: str) -> int:
        state = self._state.setdefault(job_id, {})
        state["attempts"] = str(int(state.get("attempts", "0")) + 1)
        return int(state["attempts"])

    async def stats(self, *, recent_dead: int = 5) -> QueueStats:
        running = sum(1 for st in self._state.values() if st.get("status") == "running")
        return QueueStats(
            backend=self.name,
            waiting=self._jobs.qsize(),
            in_flight=running,
            dead=len(self.dead),
            consumers=[],
            recent_dead=[
                {"id": "", "job_id": job.job_id, "user_id": job.user_id, "reason": r}
                for job, r in reversed(self.dead[-recent_dead:])
            ],
        )

    async def close(self) -> None:
        return None


# ---- 선택 ---------------------------------------------------------------------


@lru_cache(maxsize=1)
def get_queue() -> GradingQueue:
    """REDIS_URL이 있으면 Redis Streams, 없으면 메모리 큐."""
    url = os.getenv("REDIS_URL", "").strip()
    if url:
        return RedisStreamsQueue(
            url, claim_idle_ms=int(os.getenv("GRADING_CLAIM_IDLE_MS", "300000"))
        )
    return MemoryQueue()


def worker_runs_in_api() -> bool:
    """API 프로세스 안에서 워커를 돌릴지. 메모리 큐면 항상, Redis면 설정으로."""
    if get_queue().name == "memory":
        return True
    return os.getenv("GRADING_WORKER_IN_API", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
