"""관리자 모니터링 API 테스트: 권한(누가 들어올 수 있나)과 집계 값."""

import asyncio
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from backend import security
from backend.orm.models import AIQuotaRejections, AIRequests, OAuthAccounts, Users
from backend.orm.session import db_engine
from backend.services import admin
from backend.services.grading_queue import GradingJob, MemoryQueue

ADMIN_EMAIL = "Owner@Example.com"
ENDPOINTS = ("/admin/metrics", "/admin/users", "/admin/queue")


def _auth(user: Users) -> dict[str, str]:
    token = security.create_access_token(user.id, is_guest=user.is_guest)
    return {"Authorization": f"Bearer {token}"}


def _make_user(*, google_email: str | None = None, is_guest: bool = False) -> Users:
    with Session(db_engine) as session:
        user = Users(user_name=f"u-{uuid4().hex[:8]}", is_guest=is_guest)
        session.add(user)
        session.commit()
        if google_email is not None:
            session.add(
                OAuthAccounts(
                    user_id=user.id,
                    provider="google",
                    provider_user_id=uuid4().hex,
                    email=google_email,
                )
            )
            session.commit()
        session.refresh(user)
        return user


@pytest.fixture(autouse=True)
def _admin_env(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", f" {ADMIN_EMAIL.lower()} , other@example.com")


@pytest.fixture
def admin_user():
    return _make_user(google_email=ADMIN_EMAIL)


def test_admin_endpoints_require_login(client):
    for path in ENDPOINTS:
        assert client.get(path).status_code == 401


def test_non_admins_are_forbidden(client, monkeypatch):
    guest = _make_user(is_guest=True)
    member = _make_user(google_email="someone@example.com")
    # users.email은 사용자가 직접 바꿀 수 있으므로 권한 판단에 쓰이면 안 된다.
    impostor = _make_user(google_email="impostor@example.com")
    patched = client.patch(
        "/auth/me", json={"email": ADMIN_EMAIL}, headers=_auth(impostor)
    )
    assert patched.status_code == 200
    for user in (guest, member, impostor):
        for path in ENDPOINTS:
            assert client.get(path, headers=_auth(user)).status_code == 403, path
        assert client.get("/auth/me", headers=_auth(user)).json()["is_admin"] is False


def test_guest_is_never_admin_even_with_allowed_email():
    guest = _make_user(google_email=ADMIN_EMAIL, is_guest=True)
    with Session(db_engine) as session:
        assert admin.is_admin(session, session.get(Users, guest.id)) is False


def test_admin_access_follows_env(client, admin_user, monkeypatch):
    me = client.get("/auth/me", headers=_auth(admin_user)).json()
    assert me["is_admin"] is True
    assert client.get("/admin/metrics", headers=_auth(admin_user)).status_code == 200

    # 목록에서 빼면 기존 토큰으로도 바로 막힌다.
    monkeypatch.setenv("ADMIN_EMAILS", "")
    assert client.get("/admin/metrics", headers=_auth(admin_user)).status_code == 403


def test_metrics_and_users_aggregate_usage(client, admin_user):
    days = 7
    before = client.get(
        f"/admin/metrics?days={days}", headers=_auth(admin_user)
    ).json()["totals"]

    heavy = _make_user(google_email="heavy@example.com")
    now = datetime.now(tz=ZoneInfo("Asia/Seoul")).replace(tzinfo=None)
    with Session(db_engine) as session:
        for latency in (1_000, 2_000, 3_000, 4_000):
            session.add(
                AIRequests(
                    user_id=heavy.id,
                    feature="grading",
                    status="ok",
                    latency_ms=latency,
                    input_tokens=1_000,
                    output_tokens=100,
                    cost_usd=0.01,
                    created_at=now,
                )
            )
        session.add(
            AIRequests(
                user_id=heavy.id,
                feature="grading",
                status="error",
                latency_ms=500,
                input_tokens=100,
                output_tokens=0,
                cost_usd=0.001,
                created_at=now,
            )
        )
        # 아직 처리 중인 채점은 실패율 분모에 들어가지 않는다.
        session.add(
            AIRequests(
                user_id=heavy.id, feature="grading", status="queued", created_at=now
            )
        )
        # 기간 밖 기록은 빠진다.
        session.add(
            AIRequests(
                user_id=heavy.id,
                feature="grading",
                status="ok",
                latency_ms=99_000,
                input_tokens=5_000,
                created_at=now - timedelta(days=30),
            )
        )
        session.add(
            AIQuotaRejections(
                user_id=heavy.id,
                feature="grading",
                limit_kind="requests",
                created_at=now,
            )
        )
        session.commit()

    body = client.get(f"/admin/metrics?days={days}", headers=_auth(admin_user)).json()
    totals = body["totals"]
    assert len(body["daily"]) == days
    assert totals["signups_member"] == before["signups_member"] + 1
    assert totals["gradings"] == before["gradings"] + 5
    assert totals["grading_errors"] == before["grading_errors"] + 1
    assert totals["ai_requests"] == before["ai_requests"] + 6
    assert totals["tokens"] == before["tokens"] + 4 * 1_100 + 100
    assert totals["quota_hits"] == before["quota_hits"] + 1
    assert totals["cost_usd"] == pytest.approx(before["cost_usd"] + 0.041)
    today = body["daily"][-1]
    assert today["grading_p95_ms"] is not None and today["grading_p95_ms"] < 99_000

    users = client.get(f"/admin/users?days={days}", headers=_auth(admin_user)).json()
    [row] = [u for u in users if u["user_id"] == str(heavy.id)]
    assert row["requests"] == 6 and row["errors"] == 1
    assert row["tokens"] == 4 * 1_100 + 100
    assert row["quota_hits"] == 1 and row["is_guest"] is False


def test_percentile_matches_linear_interpolation():
    assert admin.percentile([], 0.5) is None
    assert admin.percentile([1_000, 2_000, 3_000, 4_000], 0.5) == 2_500
    assert admin.percentile([1_000, 2_000, 3_000, 4_000], 0.95) == pytest.approx(3_850)


def test_quota_rejection_is_recorded(client, monkeypatch):
    from test_ai_usage import FakeRubricAgent

    from backend.depends import get_rubric_agent

    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "1")
    security.signup_limiter.reset()
    token = client.post("/auth/guest").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    user_id = client.get("/auth/me", headers=headers).json()["id"]
    client.app.dependency_overrides[get_rubric_agent] = FakeRubricAgent
    try:
        codes = [
            client.post(
                "/problems/rubric-gen", json={"content": "문제"}, headers=headers
            ).status_code
            for _ in range(3)
        ]
    finally:
        client.app.dependency_overrides.pop(get_rubric_agent, None)
    assert codes == [200, 429, 429]
    with Session(db_engine) as session:
        rows = session.exec(
            select(AIQuotaRejections).where(AIQuotaRejections.user_id == UUID(user_id))
        ).all()
    assert [(r.feature, r.limit_kind) for r in rows] == [("rubric", "requests")] * 2


def test_queue_status_endpoint(client, admin_user):
    body = client.get("/admin/queue", headers=_auth(admin_user)).json()
    assert body["backend"] in {"memory", "redis"}
    assert body["in_flight"] >= 0 and body["dead"] >= 0


def test_memory_queue_stats_counts_waiting_and_dead():
    asyncio.run(_memory_queue_scenario())


async def _memory_queue_scenario():
    queue = MemoryQueue()
    job = GradingJob("j1", "u1", "s1", "a1", "r1")
    await queue.enqueue(job)
    await queue.enqueue(GradingJob("j2", "u1", "s1", "a2", "r2"))
    delivery = await queue.next_delivery("w", block_ms=10)
    await queue.set_state(delivery.job.job_id, status="running")
    await queue.dead_letter(delivery, "boom")
    stats = await queue.stats()
    assert stats.waiting == 1
    assert stats.in_flight == 1
    assert stats.dead == 1 and stats.recent_dead[0]["reason"] == "boom"
