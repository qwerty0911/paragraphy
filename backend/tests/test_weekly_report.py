import asyncio
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from shared.schema.analysis import AnalysisResult
from sqlmodel import Session
from test_grading_stream import EMPTY_GRAMMAR, SCORES

from backend import security
from backend.orm.models import AnalysisResults, Users
from backend.orm.session import db_engine
from backend.services import weekly_report, weekly_report_scheduler
from backend.services.grading import save_grading_new_session
from backend.services.weekly_report import (
    latest_completed_weekly_period,
    recent_weekly_period,
)

KST = ZoneInfo("Asia/Seoul")


def test_recent_period_includes_answers_graded_today():
    # 월요일 저녁: 완료된 주간은 오늘 정오에 끝나서 오후 채점분이 빠진다.
    monday_evening = datetime(2026, 12, 7, 20, 0, tzinfo=KST)
    graded_at = monday_evening - timedelta(hours=3)

    _, completed_end = latest_completed_weekly_period(monday_evening)
    recent_start, recent_end = recent_weekly_period(monday_evening)

    assert not graded_at < completed_end
    assert recent_start <= graded_at < recent_end
    assert recent_end - recent_start == timedelta(days=7)


def test_manual_report_without_results_explains_why(client):
    token = client.post("/auth/guest").json()["access_token"]
    response = client.post(
        "/skill-reports/weekly", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 422
    assert "최근 7일" in response.json()["detail"]


def _grade_at(client, graded_at) -> UUID:
    """``graded_at``에 채점된 답안이 있는 게스트를 만들고 사용자 ID를 돌려준다."""
    security.signup_limiter.reset()
    headers = {
        "Authorization": f"Bearer {client.post('/auth/guest').json()['access_token']}"
    }
    problem_id = client.get("/problems/", headers=headers).json()[0]["id"]
    session_id = client.post(
        "/sessions/", json={"problem_id": problem_id}, headers=headers
    ).json()["id"]
    answer_id = client.post(
        f"/sessions/{session_id}/answers",
        json={"user_answer": "답", "status": "submitted"},
        headers=headers,
    ).json()["answer_id"]
    saved = save_grading_new_session(
        UUID(answer_id),
        AnalysisResult(
            grammar_result=EMPTY_GRAMMAR, criteria_scores=SCORES, overall_comment="c"
        ),
    )
    with Session(db_engine) as db:
        row = db.get(AnalysisResults, saved.id)
        row.created_at = graded_at
        db.add(row)
        db.commit()
    return UUID(client.get("/auth/me", headers=headers).json()["id"])


def test_one_users_db_error_does_not_stop_the_batch(client, monkeypatch):
    start, end = datetime(2025, 3, 3, 12), datetime(2025, 3, 10, 12)  # noqa: DTZ001 - 앱은 KST naive 시각을 쓴다
    users = {_grade_at(client, start + timedelta(days=day)) for day in (0, 1, 2)}
    outside = _grade_at(client, end)
    reached, succeeded = [], []

    async def create(user_id, _start, _end, _result_db, report_db, _agent):
        reached.append(user_id)
        if len(reached) == 1:
            report_db.session.add(Users(id=user_id, user_name="dup"))
            report_db.session.flush()
        report_db.get_by_user(user_id)
        succeeded.append(user_id)

    monkeypatch.setattr(weekly_report, "create_weekly_report", create)
    asyncio.run(weekly_report.generate_weekly_reports_for_period(start, end))

    assert set(reached) == users
    assert outside not in reached
    assert len(succeeded) == 2


def test_scheduler_catches_up_when_the_server_starts(monkeypatch):
    periods = []

    async def run():
        stop = asyncio.Event()

        async def batch(start, end):
            periods.append((start, end))
            stop.set()

        monkeypatch.setattr(
            weekly_report_scheduler, "generate_weekly_reports_for_period", batch
        )
        await asyncio.wait_for(
            weekly_report_scheduler.run_weekly_report_scheduler(stop), timeout=5
        )

    asyncio.run(run())
    assert periods == [latest_completed_weekly_period()]
