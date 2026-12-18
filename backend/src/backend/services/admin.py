"""관리자 권한과 운영 지표 집계.

관리자 판정
----------
``ADMIN_EMAILS``(쉼표 구분) 허용 목록과 **Google이 확인해 준 이메일**을 비교한다.

- ``users.email``은 사용자가 ``PATCH /auth/me``로 마음대로 바꿀 수 있는 주간 리포트 수신 주소라
  권한 판단에 쓰면 안 된다. 대신 Google 로그인 때 ``email_verified``가 참인 경우에만 저장되는
  ``oauth_accounts.email``을 본다.
- 게스트는 항상 관리자가 아니다.
- JWT에 관리자 여부를 넣지 않고 요청마다 DB와 환경변수로 판단한다. 목록에서 빼면 토큰이
  남아 있어도 바로 권한이 사라진다.

지표 집계
--------
일별 합계는 SQL ``GROUP BY date(created_at)``로 구한다(SQLite·Postgres 공통).
채점 지연시간 p50/p95는 DB마다 함수가 달라(Postgres ``percentile_cont``, SQLite 없음)
해당 기간 채점 지연시간만 읽어 파이썬에서 계산한다. 지금 규모(하루 수백 건, 최대 90일)에서는
충분하고, 커지면 Postgres 전용 쿼리나 일별 롤업 테이블로 바꾸면 된다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, func
from sqlmodel import Session, select

from backend.orm.models import AIQuotaRejections, AIRequests, OAuthAccounts, Users
from backend.services.ai_usage import today_start

# ---- 권한 ---------------------------------------------------------------------


def admin_emails() -> frozenset[str]:
    raw = os.getenv("ADMIN_EMAILS", "")
    return frozenset(e.strip().lower() for e in raw.split(",") if e.strip())


def is_admin(session: Session, user: Users | None) -> bool:
    if user is None or user.is_guest:
        return False
    allowed = admin_emails()
    if not allowed:
        return False
    emails = session.exec(
        select(OAuthAccounts.email).where(
            OAuthAccounts.user_id == user.id,
            OAuthAccounts.provider == "google",
            OAuthAccounts.email.is_not(None),  # type: ignore[union-attr]
        )
    ).all()
    return any(email.lower() in allowed for email in emails if email)


# ---- 집계 ---------------------------------------------------------------------


def window_start(days: int) -> datetime:
    """오늘(KST)을 포함한 최근 ``days``일의 시작 시각(naive KST, DB 저장 형식과 같음)."""
    return (today_start() - timedelta(days=days - 1)).replace(tzinfo=None)


def _day(value: object) -> date:
    """``date(created_at)`` 결과: Postgres는 date, SQLite는 'YYYY-MM-DD' 문자열."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def percentile(values: list[int], q: float) -> float | None:
    """선형 보간 백분위(Postgres ``percentile_cont``와 같은 방식)."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


@dataclass(slots=True)
class DailyRow:
    day: date
    signups_member: int = 0
    signups_guest: int = 0
    ai_requests: int = 0
    ai_errors: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    gradings: int = 0
    grading_errors: int = 0
    grading_p50_ms: float | None = None
    grading_p95_ms: float | None = None
    quota_hits: int = 0


def daily_metrics(session: Session, days: int) -> list[DailyRow]:
    since = window_start(days)
    first = since.date()
    rows = {
        first + timedelta(days=i): DailyRow(first + timedelta(days=i))
        for i in range(days)
    }

    def bucket(value: object) -> DailyRow | None:
        return rows.get(_day(value))

    # 가입
    signup_day = func.date(Users.created_at)
    for day, is_guest, count in session.exec(
        select(signup_day, Users.is_guest, func.count(Users.id))
        .where(Users.created_at >= since)
        .group_by(signup_day, Users.is_guest)
    ).all():
        if (row := bucket(day)) is not None:
            if is_guest:
                row.signups_guest += int(count)
            else:
                row.signups_member += int(count)

    # AI 요청 전체 + 채점만 따로
    req_day = func.date(AIRequests.created_at)
    is_error = case((AIRequests.status == "error", 1), else_=0)
    # 끝난 채점(ok/error)만 센다. queued/running은 실패율 분모에서 빠진다.
    is_grading = case(
        (
            (AIRequests.feature == "grading") & AIRequests.status.in_(("ok", "error")),  # type: ignore[attr-defined]
            1,
        ),
        else_=0,
    )
    is_grading_error = case(
        ((AIRequests.feature == "grading") & (AIRequests.status == "error"), 1),
        else_=0,
    )
    for day, count, errors, tokens, cost, gradings, grading_errors in session.exec(
        select(
            req_day,
            func.count(AIRequests.id),
            func.sum(is_error),
            func.coalesce(
                func.sum(AIRequests.input_tokens + AIRequests.output_tokens), 0
            ),
            func.coalesce(func.sum(AIRequests.cost_usd), 0.0),
            func.sum(is_grading),
            func.sum(is_grading_error),
        )
        .where(AIRequests.created_at >= since)
        .group_by(req_day)
    ).all():
        if (row := bucket(day)) is not None:
            row.ai_requests = int(count)
            row.ai_errors = int(errors or 0)
            row.tokens = int(tokens)
            row.cost_usd = round(float(cost), 6)
            row.gradings = int(gradings or 0)
            row.grading_errors = int(grading_errors or 0)

    # 채점 지연시간 분포(성공한 채점만). 워커가 작업을 잡은 뒤 끝날 때까지라 큐 대기는 빠진다.
    latencies: dict[date, list[int]] = {}
    for created_at, latency in session.exec(
        select(AIRequests.created_at, AIRequests.latency_ms).where(
            AIRequests.created_at >= since,
            AIRequests.feature == "grading",
            AIRequests.status == "ok",
            AIRequests.latency_ms.is_not(None),  # type: ignore[union-attr]
        )
    ).all():
        latencies.setdefault(created_at.date(), []).append(int(latency))
    for day, values in latencies.items():
        if (row := rows.get(day)) is not None:
            row.grading_p50_ms = percentile(values, 0.5)
            row.grading_p95_ms = percentile(values, 0.95)

    # 한도 초과(429)
    hit_day = func.date(AIQuotaRejections.created_at)
    for day, count in session.exec(
        select(hit_day, func.count(AIQuotaRejections.id))
        .where(AIQuotaRejections.created_at >= since)
        .group_by(hit_day)
    ).all():
        if (row := bucket(day)) is not None:
            row.quota_hits = int(count)

    return [rows[day] for day in sorted(rows)]


def grading_latency_overall(
    session: Session, days: int
) -> tuple[float | None, float | None]:
    values = [
        int(v)
        for v in session.exec(
            select(AIRequests.latency_ms).where(
                AIRequests.created_at >= window_start(days),
                AIRequests.feature == "grading",
                AIRequests.status == "ok",
                AIRequests.latency_ms.is_not(None),  # type: ignore[union-attr]
            )
        ).all()
    ]
    return percentile(values, 0.5), percentile(values, 0.95)


def total_users(session: Session) -> tuple[int, int]:
    """(Google 회원 수, 게스트 수) 전체 누적."""
    member = guest = 0
    for is_guest, count in session.exec(
        select(Users.is_guest, func.count(Users.id)).group_by(Users.is_guest)
    ).all():
        if is_guest:
            guest = int(count)
        else:
            member = int(count)
    return member, guest


@dataclass(slots=True)
class UserUsageRow:
    user_id: UUID
    user_name: str
    is_guest: bool
    requests: int
    errors: int
    tokens: int
    cost_usd: float
    quota_hits: int
    last_active: datetime | None


def top_users(session: Session, days: int, limit: int) -> list[UserUsageRow]:
    """기간 내 비용(없으면 토큰) 순 상위 사용자. 한도에만 막힌 사용자도 포함한다."""
    since = window_start(days)
    usage = {
        user_id: (int(count), int(errors or 0), int(tokens), float(cost), last)
        for user_id, count, errors, tokens, cost, last in session.exec(
            select(
                AIRequests.user_id,
                func.count(AIRequests.id),
                func.sum(case((AIRequests.status == "error", 1), else_=0)),
                func.coalesce(
                    func.sum(AIRequests.input_tokens + AIRequests.output_tokens), 0
                ),
                func.coalesce(func.sum(AIRequests.cost_usd), 0.0),
                func.max(AIRequests.created_at),
            )
            .where(AIRequests.created_at >= since)
            .group_by(AIRequests.user_id)
        ).all()
    }
    hits = {
        user_id: int(count)
        for user_id, count in session.exec(
            select(AIQuotaRejections.user_id, func.count(AIQuotaRejections.id))
            .where(AIQuotaRejections.created_at >= since)
            .group_by(AIQuotaRejections.user_id)
        ).all()
    }
    user_ids = set(usage) | set(hits)
    if not user_ids:
        return []
    users = {
        u.id: u
        for u in session.exec(select(Users).where(Users.id.in_(user_ids))).all()  # type: ignore[attr-defined]
    }
    result = []
    for user_id in user_ids:
        user = users.get(user_id)
        count, errors, tokens, cost, last = usage.get(user_id, (0, 0, 0, 0.0, None))
        result.append(
            UserUsageRow(
                user_id=user_id,
                user_name=user.user_name if user else "(삭제된 사용자)",
                is_guest=bool(user and user.is_guest),
                requests=count,
                errors=errors,
                tokens=tokens,
                cost_usd=round(cost, 6),
                quota_hits=hits.get(user_id, 0),
                last_active=last,
            )
        )
    result.sort(key=lambda r: (r.cost_usd, r.tokens, r.quota_hits), reverse=True)
    return result[:limit]
