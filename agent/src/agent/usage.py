"""LLM 호출별 사용량(토큰·지연시간) 수집.

그래프 노드는 ``agent.model``이 만든 모델만 쓰므로, 그 모델에 이 모듈의
``UsageCallbackHandler``를 붙여 두면 호출부를 바꾸지 않고 모든 LLM 호출을 잡을 수 있다.

호출자(백엔드)는 요청 하나를 ``collect_usage()``로 감싼다. 그 안에서 일어난 LLM 호출은
``ContextVar``로 찾은 수집기에 쌓인다. LangGraph는 노드를 별도 태스크·스레드에서
실행하지만 컨텍스트를 복사해 넘기므로 같은 수집기 객체를 보게 된다.

수집기가 없으면(평가 스크립트 등) 핸들러는 아무것도 하지 않는다.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult


@dataclass(slots=True)
class LLMCallUsage:
    """LLM API 호출 1회의 사용량."""

    model: str
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: int = 0
    # 첫 토큰까지 걸린 시간(스트리밍일 때만). 체감 지연시간 지표로 쓴다.
    ttft_ms: int | None = None
    ok: bool = True
    error: str | None = None


@dataclass(slots=True)
class UsageCollector:
    calls: list[LLMCallUsage] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, call: LLMCallUsage) -> None:
        with self._lock:
            self.calls.append(call)


_current: ContextVar[UsageCollector | None] = ContextVar(
    "paragraphy_llm_usage", default=None
)


@contextmanager
def collect_usage() -> Iterator[UsageCollector]:
    """이 블록 안에서 일어난 LLM 호출을 모은다."""
    collector = UsageCollector()
    token = _current.set(collector)
    try:
        yield collector
    finally:
        _current.reset(token)


@dataclass(slots=True)
class _Pending:
    started: float
    model: str
    first_token: float | None = None


def _usage_from_message(message: BaseMessage | None) -> dict[str, Any]:
    usage = getattr(message, "usage_metadata", None) or {}
    return dict(usage)


class UsageCallbackHandler(BaseCallbackHandler):
    """LangChain 콜백으로 호출 시작~끝 시간과 토큰 수를 기록한다."""

    # 스레드풀로 넘기지 않고 이벤트가 난 자리에서 바로 실행한다(가볍고, 순서 보장).
    run_inline = True

    def __init__(self, default_model: str) -> None:
        self.default_model = default_model
        self._pending: dict[UUID, _Pending] = {}
        self._lock = threading.Lock()

    def _start(self, run_id: UUID, metadata: dict[str, Any] | None) -> None:
        if _current.get() is None:
            return
        model = (metadata or {}).get("ls_model_name") or self.default_model
        with self._lock:
            self._pending[run_id] = _Pending(started=time.perf_counter(), model=model)

    def _pop(self, run_id: UUID) -> _Pending | None:
        with self._lock:
            return self._pending.pop(run_id, None)

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._start(run_id, metadata)

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._start(run_id, metadata)

    def on_llm_new_token(self, token: str, *, run_id: UUID, **kwargs: Any) -> None:
        with self._lock:
            pending = self._pending.get(run_id)
            if pending is not None and pending.first_token is None:
                pending.first_token = time.perf_counter()

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        pending = self._pop(run_id)
        collector = _current.get()
        if pending is None or collector is None:
            return
        now = time.perf_counter()

        message: BaseMessage | None = None
        if response.generations and response.generations[0]:
            generation = response.generations[0][0]
            if isinstance(generation, ChatGeneration):
                message = generation.message
        usage = _usage_from_message(message)
        input_details = usage.get("input_token_details") or {}
        output_details = usage.get("output_token_details") or {}
        response_model = (getattr(message, "response_metadata", {}) or {}).get(
            "model_name"
        ) or (response.llm_output or {}).get("model_name")

        collector.add(
            LLMCallUsage(
                model=response_model or pending.model,
                input_tokens=int(usage.get("input_tokens") or 0),
                cached_input_tokens=int(input_details.get("cache_read") or 0),
                output_tokens=int(usage.get("output_tokens") or 0),
                reasoning_tokens=int(output_details.get("reasoning") or 0),
                latency_ms=round((now - pending.started) * 1000),
                ttft_ms=round((pending.first_token - pending.started) * 1000)
                if pending.first_token is not None
                else None,
            )
        )

    def on_llm_error(
        self, error: BaseException, *, run_id: UUID, **kwargs: Any
    ) -> None:
        pending = self._pop(run_id)
        collector = _current.get()
        if pending is None or collector is None:
            return
        collector.add(
            LLMCallUsage(
                model=pending.model,
                latency_ms=round((time.perf_counter() - pending.started) * 1000),
                ok=False,
                error=f"{type(error).__name__}: {error}"[:500],
            )
        )


__all__ = ["LLMCallUsage", "UsageCallbackHandler", "UsageCollector", "collect_usage"]
