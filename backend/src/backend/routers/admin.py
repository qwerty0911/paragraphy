"""관리자 모니터링 API. 모든 엔드포인트가 ``require_admin``을 거친다.

- ``GET /admin/metrics?days=14``: 기간 합계 + 일별 추이(가입, AI 요청·토큰·비용, 채점 수·실패율·
  지연시간 p50/p95, 한도 초과 횟수)
- ``GET /admin/users?days=14&limit=20``: 사용자별 토큰·비용·한도 초과 상위
- ``GET /admin/queue``: 채점 큐 상태(대기, 처리 중, dead letter, 워커)
"""

from dataclasses import asdict
from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from backend.depends import AdminOnlyDep, RequestDBDep
from backend.services import admin
from backend.services.grading_queue import get_queue

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[AdminOnlyDep])


class DailyMetrics(BaseModel):
    day: date
    signups_member: int
    signups_guest: int
    ai_requests: int
    ai_errors: int
    tokens: int
    cost_usd: float
    gradings: int
    grading_errors: int
    grading_p50_ms: float | None
    grading_p95_ms: float | None
    quota_hits: int


class MetricsTotals(BaseModel):
    users_member: int
    users_guest: int
    signups_member: int
    signups_guest: int
    ai_requests: int
    ai_errors: int
    tokens: int
    cost_usd: float
    gradings: int
    grading_errors: int
    grading_failure_rate: float | None
    grading_p50_ms: float | None
    grading_p95_ms: float | None
    quota_hits: int


class AdminMetrics(BaseModel):
    days: int
    since: datetime
    totals: MetricsTotals
    daily: list[DailyMetrics]


class UserUsage(BaseModel):
    user_id: UUID
    user_name: str
    is_guest: bool
    requests: int
    errors: int
    tokens: int
    cost_usd: float
    quota_hits: int
    last_active: datetime | None


class QueueStatus(BaseModel):
    backend: str
    waiting: int | None
    in_flight: int
    dead: int
    consumers: list[dict[str, Any]]
    recent_dead: list[dict[str, str]]


@router.get("/metrics", response_model=AdminMetrics)
def metrics(
    request_db: RequestDBDep, days: int = Query(14, ge=1, le=90)
) -> AdminMetrics:
    daily = admin.daily_metrics(request_db, days)
    p50, p95 = admin.grading_latency_overall(request_db, days)
    member, guest = admin.total_users(request_db)
    gradings = sum(d.gradings for d in daily)
    grading_errors = sum(d.grading_errors for d in daily)
    return AdminMetrics(
        days=days,
        since=admin.window_start(days),
        totals=MetricsTotals(
            users_member=member,
            users_guest=guest,
            signups_member=sum(d.signups_member for d in daily),
            signups_guest=sum(d.signups_guest for d in daily),
            ai_requests=sum(d.ai_requests for d in daily),
            ai_errors=sum(d.ai_errors for d in daily),
            tokens=sum(d.tokens for d in daily),
            cost_usd=round(sum(d.cost_usd for d in daily), 6),
            gradings=gradings,
            grading_errors=grading_errors,
            grading_failure_rate=round(grading_errors / gradings, 4)
            if gradings
            else None,
            grading_p50_ms=p50,
            grading_p95_ms=p95,
            quota_hits=sum(d.quota_hits for d in daily),
        ),
        daily=[DailyMetrics(**asdict(d)) for d in daily],
    )


@router.get("/users", response_model=list[UserUsage])
def users(
    request_db: RequestDBDep,
    days: int = Query(14, ge=1, le=90),
    limit: int = Query(20, ge=1, le=100),
) -> list[UserUsage]:
    return [UserUsage(**asdict(r)) for r in admin.top_users(request_db, days, limit)]


@router.get("/queue", response_model=QueueStatus)
async def queue_status() -> QueueStatus:
    try:
        stats = await get_queue().stats()
    except Exception as exc:  # Redis 장애도 관리자 화면에서는 보여야 한다
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"채점 큐에 연결하지 못했어요: {type(exc).__name__}",
        ) from exc
    return QueueStatus(**asdict(stats))
