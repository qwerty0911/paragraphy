"""채점 결과 캐시.

같은 문제·같은 채점 기준·같은 답안·같은 모델 설정이면 채점 결과를 다시 쓴다. LLM을 한 번도
부르지 않으므로 비용 0, 응답은 수십 ms다.

언제 맞나
- 사용자가 고치지 않은 답안을 다시 채점할 때(새로고침 후 다시 누르기, 결과 화면에서 재채점)
- 데모·발표에서 같은 예시 답안을 여러 번 채점할 때

키에는 사용자 정보가 없다. 답안 글자까지 같아야 맞으므로 다른 사람의 결과가 섞여도 같은
답안에 대한 같은 채점이다. 모델·복제본 수·채점 프롬프트가 바뀌면 키가 바뀌어 저절로 무효가
된다(Langfuse에서 프롬프트 버전만 바꾼 경우는 TTL이 지나야 반영된다).

``GRADING_RESULT_CACHE_TTL_SECONDS`` (기본 7일, 0이면 끔).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from functools import lru_cache
from typing import Protocol

from agent.config import settings
from agent.integrations.prompts import GRADING_AGENT_PROMPT, PROMPT_TEMPLATES
from agent.integrations.spelling import is_configured as spelling_configured
from shared.schema.analysis import AnalysisRequest, AnalysisResult

logger = logging.getLogger(__name__)

PREFIX = "paragraphy:grading:cache"
# 저장된 결과를 못 쓰게 됐을 때 올린다. 2: 맞춤법 검사에 실패한 결과가 섞여 있던 1을 버린다.
VERSION = 2


def ttl_seconds() -> int:
    try:
        return int(os.getenv("GRADING_RESULT_CACHE_TTL_SECONDS", str(7 * 24 * 3600)))
    except ValueError:
        return 0


def cache_key(request: AnalysisRequest) -> str:
    problem = request.problem
    payload = {
        "version": VERSION,
        "problem": problem.content,
        "model_answer": problem.model_answer,
        "rubrics": [(r.criteria, r.description) for r in problem.rubrics],
        "answer": request.user_answer.strip(),
        "model": settings.ai_cloud_model,
        "replicas": settings.ai_cloud_grading_replicas,
        "prompt": PROMPT_TEMPLATES[GRADING_AGENT_PROMPT],
        "spelling": spelling_configured(),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def is_cacheable(result: AnalysisResult) -> bool:
    """맞춤법 검사가 장애로 빠진 결과는 캐시하지 않는다.

    캐시하면 검사 서버가 복구된 뒤에도 같은 답안에 계속 빈 결과가 나온다. 검사를 아예 설정하지
    않은 환경(부하 테스트 등)에서는 다시 채점해도 같으므로 캐시한다.
    """
    return not (result.grammar_result.failed and spelling_configured())


class GradingCache(Protocol):
    async def get(self, key: str) -> AnalysisResult | None: ...

    async def set(self, key: str, result: AnalysisResult) -> None: ...


class RedisGradingCache:
    def __init__(self, redis, ttl: int) -> None:
        self.redis = redis
        self.ttl = ttl

    async def get(self, key: str) -> AnalysisResult | None:
        raw = await self.redis.get(f"{PREFIX}:{key}")
        return AnalysisResult.model_validate_json(raw) if raw else None

    async def set(self, key: str, result: AnalysisResult) -> None:
        await self.redis.set(f"{PREFIX}:{key}", result.model_dump_json(), ex=self.ttl)


class MemoryGradingCache:
    def __init__(self, ttl: int, max_items: int = 1_000) -> None:
        self.ttl = ttl
        self.max_items = max_items
        self._items: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> AnalysisResult | None:
        item = self._items.get(key)
        if item is None or item[0] < time.time():
            self._items.pop(key, None)
            return None
        return AnalysisResult.model_validate_json(item[1])

    async def set(self, key: str, result: AnalysisResult) -> None:
        if len(self._items) >= self.max_items:
            self._items.pop(next(iter(self._items)))
        self._items[key] = (time.time() + self.ttl, result.model_dump_json())


class NoCache:
    async def get(self, key: str) -> AnalysisResult | None:
        return None

    async def set(self, key: str, result: AnalysisResult) -> None:
        return None


@lru_cache(maxsize=1)
def get_cache() -> GradingCache:
    from backend.services.grading_queue import RedisStreamsQueue, get_queue

    ttl = ttl_seconds()
    if ttl <= 0:
        return NoCache()
    queue = get_queue()
    if isinstance(queue, RedisStreamsQueue):
        return RedisGradingCache(queue.redis, ttl)
    return MemoryGradingCache(ttl)
