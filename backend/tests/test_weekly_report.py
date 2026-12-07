from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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
