"""Shared weekly-period and report-generation workflow."""

import asyncio
import logging
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from agent import SkillReportAgent
from shared.protocol import SkillReportAgentProtocol
from shared.schema.skill_report import GradedAnswerReview, WeeklySkillReportRequest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from backend.orm.crud import CRUDAnalysisResult, CRUDUserSkillReport
from backend.orm.models import UserSkillReports
from backend.schema.skill_report import UserSkillReportCreate

KST = ZoneInfo("Asia/Seoul")
WEEKLY_PERIOD_TYPE = "weekly"
WEEKLY_REPORT_HOUR = 12


def _as_kst(value: datetime | None = None) -> datetime:
    current = value or datetime.now(tz=KST)
    if current.tzinfo is None:
        return current.replace(tzinfo=KST)
    return current.astimezone(KST)


def _monday_noon(value: datetime) -> datetime:
    monday = value - timedelta(days=value.weekday())
    return monday.replace(hour=WEEKLY_REPORT_HOUR, minute=0, second=0, microsecond=0)


def latest_completed_weekly_period(
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Return the latest completed Monday-noon-to-Monday-noon period."""
    current = _as_kst(now)
    this_monday_noon = _monday_noon(current)
    period_end = (
        this_monday_noon
        if current >= this_monday_noon
        else this_monday_noon - timedelta(days=7)
    )
    return period_end - timedelta(days=7), period_end


def recent_weekly_period(now: datetime | None = None) -> tuple[datetime, datetime]:
    """사용자가 직접 요청할 때 쓰는 '지금까지 최근 7일' 기간."""
    period_end = _as_kst(now).replace(microsecond=0)
    return period_end - timedelta(days=7), period_end


def next_weekly_report_at(now: datetime | None = None) -> datetime:
    """Return the next Monday at noon in Korea Standard Time."""
    current = _as_kst(now)
    candidate = _monday_noon(current)
    if candidate <= current:
        candidate += timedelta(days=7)
    return candidate


async def create_weekly_report(
    user_id: UUID,
    period_start: datetime,
    period_end: datetime,
    result_db: CRUDAnalysisResult,
    report_db: CRUDUserSkillReport,
    agent: SkillReportAgentProtocol,
) -> UserSkillReports | None:
    """Create one immutable report, or return the existing snapshot.

    Returning ``None`` means that the user has no completed grading result in
    the requested period. The unique database constraint and the retry after
    ``IntegrityError`` keep this operation safe if it is later run by more
    than one worker.
    """
    existing = report_db.get_by_user_and_period(
        user_id, WEEKLY_PERIOD_TYPE, period_start, period_end
    )
    if existing is not None:
        return existing

    results = result_db.get_by_user_and_period(user_id, period_start, period_end)
    if not results:
        return None

    report_request = WeeklySkillReportRequest(
        period_start=period_start,
        period_end=period_end,
        reviews=[
            GradedAnswerReview(
                answer_id=result.answer_id,
                graded_at=result.created_at,
                criteria_scores=result.criteria_scores,
                overall_comment=result.overall_comment,
            )
            for result in results
        ],
        user_identifier=str(user_id),
    )
    generated = await agent.run(report_request)
    try:
        return report_db.create(
            UserSkillReportCreate(
                user_id=user_id,
                period_type=WEEKLY_PERIOD_TYPE,
                period_start=period_start,
                period_end=period_end,
                review_count=len(results),
                skill_scores=generated.skill_scores,
                overall_skill_comment=generated.overall_skill_comment,
                next_learning_goal=generated.next_learning_goal,
                recommended_actions=generated.recommended_actions,
            )
        )
    except IntegrityError:
        report_db.rollback()
        existing = report_db.get_by_user_and_period(
            user_id, WEEKLY_PERIOD_TYPE, period_start, period_end
        )
        if existing is None:
            raise
        return existing


async def generate_weekly_reports_for_period(
    period_start: datetime,
    period_end: datetime,
) -> None:
    """Generate reports and queue their email delivery for all users."""
    from backend.orm.crud import CRUDCoachMessage, CRUDUser
    from backend.orm.session import db_engine
    from backend.schema.coach_message import CoachMessageCreate
    from backend.services.ai_usage import track_ai_request
    from backend.services.email import (
        render_weekly_report_html,
        send_weekly_report_email,
    )

    with Session(db_engine) as session:
        user_db = CRUDUser(session)
        result_db = CRUDAnalysisResult(session)
        report_db = CRUDUserSkillReport(session)
        message_db = CRUDCoachMessage(session)
        agent = SkillReportAgent()

        for user in user_db.get_multi(limit=10_000):
            try:
                # 정기 리포트는 사용자가 직접 부른 게 아니므로 한도에서 빼고 기록만 한다.
                async with track_ai_request(
                    user.id,
                    "weekly_report_scheduled",
                    enforce_quota=False,
                    keep_empty=False,
                ):
                    report = await create_weekly_report(
                        user.id,
                        period_start,
                        period_end,
                        result_db,
                        report_db,
                        agent,
                    )
                if report is None or not user.email:
                    continue

                existing_message = message_db.get_by_report_and_type(
                    report.id, "weekly_report"
                )
                if existing_message is not None:
                    continue

                message = message_db.create(
                    CoachMessageCreate(
                        user_id=user.id,
                        skill_report_id=report.id,
                        recipient_email=user.email,
                        title="이번 주 논술 리포트가 도착했어요",
                        content=render_weekly_report_html(report),
                        scheduled_at=period_end,
                    )
                )
                await asyncio.to_thread(send_weekly_report_email, message.id)
            except Exception:
                # One user's model or SMTP failure must not prevent the rest
                # of the weekly batch from being processed.
                logging.getLogger(__name__).exception(
                    "Weekly report failed for user %s", user.id
                )
