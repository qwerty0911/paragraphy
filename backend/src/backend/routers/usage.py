"""AI 사용량 조회 API.

- ``GET /usage/me``: 오늘 쓴 양과 남은 한도, 최근 N일 기능별 집계.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlmodel import Session, select

from backend.depends import UserUUIDDep
from backend.orm.models import AIRequests, Users
from backend.orm.session import db_engine
from backend.services import ai_usage

router = APIRouter(prefix="/usage", tags=["usage"])


class QuotaStatus(BaseModel):
    requests_used: int
    requests_limit: int | None
    tokens_used: int
    tokens_limit: int | None
    cost_usd: float
    resets_at: datetime


class FeatureUsage(BaseModel):
    feature: str
    requests: int
    errors: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost_usd: float
    avg_latency_ms: float | None


class MyUsage(BaseModel):
    today: QuotaStatus
    days: int
    by_feature: list[FeatureUsage]


@router.get("/me", response_model=MyUsage)
def my_usage(user_id: UserUUIDDep, days: int = Query(7, ge=1, le=90)) -> MyUsage:
    with Session(db_engine) as session:
        user = session.get(Users, user_id)
        assert user is not None  # get_current_user_id가 이미 확인함
        quota = ai_usage.quota_for(user)
        today = ai_usage.daily_usage(session, user_id)

        since = ai_usage.today_start() - timedelta(days=days - 1)
        stmt = (
            select(
                AIRequests.feature,
                func.count(AIRequests.id),
                func.sum(case((AIRequests.status == "error", 1), else_=0)),
                func.coalesce(func.sum(AIRequests.input_tokens), 0),
                func.coalesce(func.sum(AIRequests.cached_input_tokens), 0),
                func.coalesce(func.sum(AIRequests.output_tokens), 0),
                func.coalesce(func.sum(AIRequests.cost_usd), 0.0),
                func.avg(AIRequests.latency_ms),
            )
            .where(AIRequests.user_id == user_id, AIRequests.created_at >= since)
            .group_by(AIRequests.feature)
            .order_by(AIRequests.feature)
        )
        rows = session.exec(stmt).all()

    return MyUsage(
        today=QuotaStatus(
            requests_used=today.requests,
            requests_limit=quota.requests if quota.requests > 0 else None,
            tokens_used=today.tokens,
            tokens_limit=quota.tokens if quota.tokens > 0 else None,
            cost_usd=round(today.cost_usd, 6),
            resets_at=ai_usage.today_start() + timedelta(days=1),
        ),
        days=days,
        by_feature=[
            FeatureUsage(
                feature=feature,
                requests=int(count),
                errors=int(errors or 0),
                input_tokens=int(inp),
                cached_input_tokens=int(cached),
                output_tokens=int(out),
                cost_usd=round(float(cost), 6),
                avg_latency_ms=round(float(latency), 1)
                if latency is not None
                else None,
            )
            for feature, count, errors, inp, cached, out, cost, latency in rows
        ],
    )
