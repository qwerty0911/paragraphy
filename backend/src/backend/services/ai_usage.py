"""AI 사용량 미터링과 일일 한도.

요청 하나(채점, 튜터 대화 한 턴, 루브릭 생성 등)를 ``track_ai_request``로 감싸면

1. 오늘(KST 자정 기준) 사용량을 DB에서 세어 한도를 넘었으면 429를 낸다.
2. ``ai_requests``에 ``running`` 행을 먼저 넣는다. 진행 중인 요청도 한도에 잡혀서
   동시에 여러 번 눌러 한도를 넘기는 일을 막는다.
3. 그 안에서 일어난 LLM 호출(``agent.usage``가 모음)을 ``llm_calls``에 남기고,
   토큰·비용·엔드투엔드 지연시간 합계를 요청 행에 적는다. 실패한 요청도 비용은
   들었으므로 그대로 기록한다.

예전에는 게스트 한도만 프로세스 메모리에서 셌기 때문에 재시작하면 초기화됐다.
이제 DB가 기준이라 재시작·다중 워커에도 같은 값이 나온다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from uuid import UUID
from zoneinfo import ZoneInfo

from agent.usage import LLMCallUsage, collect_usage
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlmodel import Session, select

from backend.orm.models import AIQuotaRejections, AIRequests, LLMCalls, Users
from backend.orm.session import db_engine

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


# ---- 한도 (0 이하이면 끔) ---------------------------------------------------


@dataclass(frozen=True, slots=True)
class Quota:
    requests: int
    tokens: int


def quota_for(user: Users) -> Quota:
    if user.is_guest:
        return Quota(
            requests=_env_int("GUEST_AI_DAILY_LIMIT", 15),
            tokens=_env_int("GUEST_AI_DAILY_TOKEN_LIMIT", 300_000),
        )
    return Quota(
        requests=_env_int("MEMBER_AI_DAILY_LIMIT", 100),
        tokens=_env_int("MEMBER_AI_DAILY_TOKEN_LIMIT", 2_000_000),
    )


# ---- 단가 -------------------------------------------------------------------

# USD / 1M tokens. 출처: OpenAI 모델 문서(2026-12 기준 표준 등급).
# AI_MODEL_PRICES 환경변수(JSON)로 덮어쓰거나 모델을 추가할 수 있다.
# 예) {"gpt-5.6-luna": {"input": 0.20, "cached_input": 0.02, "output": 1.20}}
DEFAULT_PRICES: dict[str, dict[str, float]] = {
    "gpt-5.6-luna": {"input": 0.20, "cached_input": 0.02, "output": 1.20},
}


@lru_cache(maxsize=1)
def model_prices() -> dict[str, dict[str, float]]:
    prices = dict(DEFAULT_PRICES)
    raw = os.getenv("AI_MODEL_PRICES", "").strip()
    if raw:
        try:
            prices.update(json.loads(raw))
        except (json.JSONDecodeError, TypeError) as exc:
            logger.warning("AI_MODEL_PRICES를 읽지 못했습니다: %s", exc)
    return prices


def _price_for(model: str) -> dict[str, float] | None:
    """정확히 같은 이름이 없으면 가장 긴 접두사로 찾는다(스냅샷 이름 대응)."""
    prices = model_prices()
    if model in prices:
        return prices[model]
    matches = [name for name in prices if model.startswith(name)]
    return prices[max(matches, key=len)] if matches else None


def estimate_cost_usd(call: LLMCallUsage) -> float | None:
    price = _price_for(call.model)
    if price is None:
        return None
    cached = min(call.cached_input_tokens, call.input_tokens)
    uncached = call.input_tokens - cached
    cached_price = price.get("cached_input", price.get("input", 0.0))
    # 출력 토큰 수에는 추론(reasoning) 토큰이 이미 포함돼 있다.
    total = (
        uncached * price.get("input", 0.0)
        + cached * cached_price
        + call.output_tokens * price.get("output", 0.0)
    )
    return total / 1_000_000


# ---- 집계 -------------------------------------------------------------------


def today_start() -> datetime:
    now = datetime.now(tz=KST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True, slots=True)
class DailyUsage:
    requests: int
    tokens: int
    cost_usd: float


def daily_usage(session: Session, user_id: UUID) -> DailyUsage:
    stmt = select(
        func.count(AIRequests.id),
        func.coalesce(func.sum(AIRequests.input_tokens + AIRequests.output_tokens), 0),
        func.coalesce(func.sum(AIRequests.cost_usd), 0.0),
    ).where(AIRequests.user_id == user_id, AIRequests.created_at >= today_start())
    requests, tokens, cost = session.exec(stmt).one()
    return DailyUsage(requests=int(requests), tokens=int(tokens), cost_usd=float(cost))


def _quota_error(
    user: Users, quota: Quota, usage: DailyUsage
) -> tuple[str, str] | None:
    """넘은 한도의 종류(``requests``/``tokens``)와 안내 문구. 안 넘었으면 None."""
    who = "게스트는" if user.is_guest else "한 계정당"
    tail = " Google로 로그인하면 계속 이용할 수 있어요." if user.is_guest else ""
    if quota.requests > 0 and usage.requests >= quota.requests:
        return (
            "requests",
            f"{who} AI 기능을 하루 {quota.requests}회까지 사용할 수 있어요.{tail}",
        )
    if quota.tokens > 0 and usage.tokens >= quota.tokens:
        return (
            "tokens",
            f"오늘 사용할 수 있는 AI 토큰({quota.tokens:,}개)을 모두 썼어요.{tail}",
        )
    return None


def _record_rejection(
    session: Session, user_id: UUID, feature: str, limit_kind: str
) -> None:
    """429 기록(관리자 화면용). 실패해도 429 응답 자체는 그대로 나가야 한다."""
    try:
        session.add(
            AIQuotaRejections(
                user_id=user_id, feature=feature[:32], limit_kind=limit_kind
            )
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("한도 초과 기록 실패 (user=%s)", user_id)


def ensure_quota(session: Session, user_id: UUID, feature: str = "unknown") -> None:
    """오늘 한도가 남았는지만 확인한다. 넘었으면 429(+ Retry-After)."""
    user = session.get(Users, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    exceeded = _quota_error(user, quota_for(user), daily_usage(session, user_id))
    if exceeded:
        limit_kind, message = exceeded
        _record_rejection(session, user_id, feature, limit_kind)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=message,
            headers={"Retry-After": str(_seconds_until_midnight())},
        )


def lock_user(session: Session, user_id: UUID) -> None:
    """커밋할 때까지 사용자 행을 잠근다(``FOR NO KEY UPDATE``라 외래 키 삽입은 막지 않는다)."""
    session.exec(
        select(Users.id).where(Users.id == user_id).with_for_update(key_share=True)
    ).first()


def start_request(
    session: Session,
    user_id: UUID,
    feature: str,
    *,
    enforce_quota: bool = True,
    status: str = "running",
) -> AIRequests:
    """한도를 확인하고 요청 행을 만든다. 넘었으면 429.

    큐에 넣는 작업은 ``status="queued"``로 만든다. 대기 중인 작업도 한도에 잡혀서
    작업을 잔뜩 쌓아 한도를 넘기는 일을 막는다.
    """
    if enforce_quota:
        # 세고 넣는 사이에 같은 사용자의 다른 요청이 끼어들면 한도를 넘긴다. 사용자 행을
        # 잠가 한 명의 요청을 줄 세운다(commit 때 풀림). SQLite는 이 잠금을 무시한다.
        lock_user(session, user_id)
        ensure_quota(session, user_id, feature)
    elif session.get(Users, user_id) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    request = AIRequests(user_id=user_id, feature=feature, status=status)
    session.add(request)
    session.commit()
    session.refresh(request)
    return request


def finish_request(
    session: Session,
    request: AIRequests,
    calls: list[LLMCallUsage],
    *,
    latency_ms: int,
    error: BaseException | None = None,
) -> AIRequests:
    rows = [
        LLMCalls(
            request_id=request.id,
            model=call.model[:100],
            input_tokens=call.input_tokens,
            cached_input_tokens=call.cached_input_tokens,
            output_tokens=call.output_tokens,
            reasoning_tokens=call.reasoning_tokens,
            latency_ms=call.latency_ms,
            ttft_ms=call.ttft_ms,
            cost_usd=estimate_cost_usd(call),
            ok=call.ok,
            error=call.error,
        )
        for call in calls
    ]
    costs = [row.cost_usd for row in rows if row.cost_usd is not None]

    request.status = "error" if error is not None else "ok"
    request.error = f"{type(error).__name__}: {error}"[:500] if error else None
    request.latency_ms = latency_ms
    request.llm_call_count = len(rows)
    request.input_tokens = sum(row.input_tokens for row in rows)
    request.cached_input_tokens = sum(row.cached_input_tokens for row in rows)
    request.output_tokens = sum(row.output_tokens for row in rows)
    request.reasoning_tokens = sum(row.reasoning_tokens for row in rows)
    request.cost_usd = sum(costs) if costs else None
    session.add(request)
    session.add_all(rows)
    session.commit()
    session.refresh(request)
    return request


def _seconds_until_midnight() -> int:
    return int(
        (today_start() + timedelta(days=1) - datetime.now(tz=KST)).total_seconds()
    )


# 아래 미터링 코드는 async 경로(SSE, 워커, WebSocket)에서 불린다. DB 호출은 동기라서
# 이벤트 루프에서 바로 부르면, 커넥션 풀이 바닥났을 때 루프 전체가 멈추고 커넥션을 돌려줄
# 다른 요청도 진행하지 못해 교착된다(부하 테스트에서 확인). 그래서 DB 작업은 스레드로 보내고,
# LLM을 기다리는 동안에는 커넥션을 붙잡지 않는다.


def _open_request(user_id: UUID, feature: str, *, enforce_quota: bool) -> AIRequests:
    with Session(db_engine) as session:
        # 읽어 둔 값은 세션을 닫은 뒤에도(detached) 그대로 쓸 수 있다.
        return start_request(session, user_id, feature, enforce_quota=enforce_quota)


def _claim_request(request_id: UUID) -> AIRequests:
    with Session(db_engine) as session:
        request = session.get(AIRequests, request_id)
        if request is None:
            raise LookupError(f"ai_requests 행이 없습니다: {request_id}")
        request.status = "running"
        session.add(request)
        session.commit()
        session.refresh(request)
        return request


def _close_request(
    request: AIRequests,
    calls: list[LLMCallUsage],
    *,
    latency_ms: int,
    error: BaseException | None,
    keep_empty: bool,
) -> None:
    with Session(db_engine) as session:
        if not calls and (error is not None or not keep_empty):
            # 404처럼 LLM을 부르기 전에 끝난 실패는 비용이 없으므로 한도에서 빼 준다.
            row = session.get(AIRequests, request.id)
            if row is not None:
                session.delete(row)
                session.commit()
            return
        finish_request(
            session,
            session.merge(request),
            calls,
            latency_ms=latency_ms,
            error=error,
        )


@asynccontextmanager
async def track_ai_request(
    user_id: UUID,
    feature: str,
    *,
    enforce_quota: bool = True,
    keep_empty: bool = True,
) -> AsyncIterator[AIRequests]:
    """AI 요청 하나를 미터링한다. 요청 DB 세션과 분리된 전용 세션을 쓴다.

    - ``enforce_quota=False``: 스케줄러처럼 사용자가 직접 부르지 않은 작업.
    - ``keep_empty=False``: LLM을 한 번도 부르지 않았으면 기록을 남기지 않는다.
    """
    request = await asyncio.to_thread(
        _open_request, user_id, feature, enforce_quota=enforce_quota
    )
    async with _meter(request, keep_empty=keep_empty):
        yield request


@asynccontextmanager
async def track_existing_request(request_id: UUID) -> AsyncIterator[AIRequests]:
    """큐에 넣을 때 만든 요청 행(``queued``)에 워커가 사용량을 채운다.

    워커가 죽었다가 다시 처리하면 같은 행을 덮어쓴다(마지막 시도 기준).
    """
    request = await asyncio.to_thread(_claim_request, request_id)
    async with _meter(request, keep_empty=True):
        yield request


@asynccontextmanager
async def _meter(request: AIRequests, *, keep_empty: bool) -> AsyncIterator[None]:
    started = time.perf_counter()
    error: BaseException | None = None
    with collect_usage() as collector:
        try:
            yield
        except BaseException as exc:
            error = exc
            raise
        finally:
            try:
                await asyncio.to_thread(
                    _close_request,
                    request,
                    list(collector.calls),
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    error=error,
                    keep_empty=keep_empty,
                )
            except Exception:  # 미터링 실패가 응답을 망치면 안 된다
                logger.exception("AI 사용량 기록 실패 (request=%s)", request.id)


def cancel_request(request_id: UUID) -> None:
    """큐에 넣지 못한 요청 행을 지워 한도에서 빼 준다."""
    with Session(db_engine) as session:
        request = session.get(AIRequests, request_id)
        if request is not None:
            session.delete(request)
            session.commit()
