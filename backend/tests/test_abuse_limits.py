"""남용 방지: 입력 길이 상한, 동시 요청 한도, 메일 발송 횟수, 내부 오류 문구 숨김."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from agent.facade import TutorChatAgent
from agent.graphs import tutor as tutor_graph
from agent.nodes.guardrails import GuardrailResult
from fastapi import HTTPException
from shared.schema.tutor import ChatMessage, TutorChatInput
from sqlmodel import Session, col, func, select
from test_ai_usage import _auth, _guest_token
from test_grading_queue import _parse_sse, answer  # noqa: F401 (fixture)
from test_grading_stream import _stream
from test_tutor_chat import _ask, _open, graded, tutor  # noqa: F401 (fixture)

from backend import limits, security
from backend.orm.models import (
    AIRequests,
    CoachMessages,
    UserAnswers,
    Users,
    UserSkillReports,
)
from backend.orm.session import db_engine
from backend.routers import skill_reports
from backend.services import ai_usage, grading_worker

SECRET = "http://secret-internal-host key=sk-secret"


async def broken_stream(_request):
    yield "stage", "input_checked"
    raise RuntimeError(SECRET)


# ---- 입력 길이 ------------------------------------------------------------------


def test_answer_length_is_limited(client, answer):  # noqa: F811
    headers = _auth(answer["token"])
    url = f"/sessions/{answer['session_id']}/answers"
    longest = "가" * limits.ANSWER_MAX_LENGTH
    body = {"user_answer": longest, "status": "submitted"}
    created = client.post(url, json=body, headers=headers)
    assert created.status_code == 200
    body["user_answer"] += "가"
    assert client.post(url, json=body, headers=headers).status_code == 422
    update = f"{url}/{created.json()['answer_id']}"
    assert client.put(update, json=body, headers=headers).status_code == 422


def test_long_answer_saved_before_the_limit_is_not_graded(client, answer):  # noqa: F811
    headers = _auth(answer["token"])
    base = answer["jobs_url"].removesuffix("/jobs")
    with Session(db_engine) as db:
        row = db.get(UserAnswers, UUID(base.split("/")[-2]))
        row.user_answer = "가" * (limits.ANSWER_MAX_LENGTH + 1)
        db.add(row)
        db.commit()
    for response in (
        client.post(answer["jobs_url"], headers=headers),
        client.get(f"{base}/stream", headers=headers),
        client.get(base, headers=headers),
    ):
        assert response.status_code == 422
        assert "10,000자" in response.json()["detail"]


def _problem(**changes) -> dict:
    return {"title": "t", "content": "c", "rubrics": [{"criteria": "a"}], **changes}


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/problems/custom", _problem(content="가" * 20_001)),
        ("/problems/custom", _problem(model_answer="가" * 10_001)),
        ("/problems/custom", _problem(rubrics=[{"criteria": "a"}] * 21)),
        (
            "/problems/custom",
            _problem(rubrics=[{"criteria": "a", "description": "가" * 2_001}]),
        ),
        ("/problems/rubric-gen", {"content": "가" * 20_001}),
        ("/problems/recommend", {"keyword": "가" * 201}),
    ],
)
def test_problem_inputs_are_limited(client, url, body):
    response = client.post(url, json=body, headers=_auth(_guest_token(client)))
    assert response.status_code == 422


def test_tutor_question_length_is_limited(client, graded, tutor):  # noqa: F811
    token, result_id = graded
    too_long = "가" * (limits.TUTOR_MESSAGE_MAX_LENGTH + 1)
    response = client.post(
        f"/results/{result_id}/chat", json={"content": too_long}, headers=_auth(token)
    )
    assert response.status_code == 422
    with _open(client, token, result_id) as ws:
        ws.receive_json()
        reply = _ask(ws, too_long)
        assert reply["type"] == "error" and "2,000자" in reply["detail"]
        assert _ask(ws, "짧은 질문")["type"] == "done"
    assert tutor == [["짧은 질문"]]


# ---- 동시 요청 ------------------------------------------------------------------


@pytest.mark.skipif(
    db_engine.dialect.name != "postgresql", reason="행 잠금은 Postgres에서만 동작한다"
)
def test_parallel_requests_cannot_pass_the_daily_limit(client, monkeypatch):
    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "5")
    headers = _auth(_guest_token(client))
    user_id = UUID(client.get("/auth/me", headers=headers).json()["id"])

    def start(_) -> bool:
        with Session(db_engine) as db:
            try:
                ai_usage.start_request(db, user_id, "grading", status="queued")
            except HTTPException:
                return False
            return True

    with ThreadPoolExecutor(10) as pool:
        accepted = sum(pool.map(start, range(40)))
    with Session(db_engine) as db:
        stored = db.exec(
            select(func.count(col(AIRequests.id))).where(AIRequests.user_id == user_id)
        ).one()
    assert accepted == stored == 5


# ---- 리포트 메일 ----------------------------------------------------------------


@pytest.fixture
def report(client):
    """Google 사용자 한 명과 그 사람의 주간 리포트."""
    with Session(db_engine) as db:
        user = Users(user_name=f"member-{uuid4().hex[:8]}")
        db.add(user)
        db.commit()
        row = UserSkillReports(
            user_id=user.id,
            period_start=ai_usage.today_start() - timedelta(days=7),
            period_end=ai_usage.today_start(),
            review_count=1,
            overall_skill_comment="총평",
            next_learning_goal="목표",
            skill_scores=[],
            recommended_actions=["실천"],
        )
        db.add(row)
        db.commit()
        token = security.create_access_token(user.id)
        return user.id, f"/skill-reports/{row.id}/email", _auth(token)


def test_report_mail_is_limited_per_day(client, report, monkeypatch):
    sent = []
    monkeypatch.setattr(skill_reports, "send_weekly_report_email", sent.append)
    monkeypatch.setenv("REPORT_EMAIL_DAILY_LIMIT", "2")
    user_id, url, headers = report

    def send(index: int):
        body = {"recipient_email": f"to{index}@example.com"}
        return client.post(url, json=body, headers=headers)

    assert [send(i).status_code for i in range(3)] == [202, 202, 429]
    assert "하루 2번" in send(3).json()["detail"]
    assert len(sent) == 2

    # 어제 보낸 메일은 오늘 횟수에 들어가지 않는다.
    with Session(db_engine) as db:
        for row in db.exec(
            select(CoachMessages).where(CoachMessages.user_id == user_id)
        ):
            row.created_at = ai_usage.today_start() - timedelta(hours=1)
            db.add(row)
        db.commit()
    assert send(4).status_code == 202


# ---- 내부 오류 문구 --------------------------------------------------------------


def test_grading_errors_hide_internals(client, answer, monkeypatch):  # noqa: F811
    monkeypatch.setattr(grading_worker, "run_grading", broken_stream)
    headers = _auth(answer["token"])
    job = client.post(answer["jobs_url"], headers=headers).json()
    events = client.get(job["events_url"], headers=headers).text
    state = client.get(f"/grading/jobs/{job['job_id']}", headers=headers)
    url = answer["jobs_url"].removesuffix("/jobs") + "/stream"
    stream = _stream(client, url, answer["token"], broken_stream).text

    assert _parse_sse(events)[-1][1] == "error"
    for text in (events, state.text, stream):
        assert "secret" not in text
        assert "다시 시도" in text


def test_tutor_errors_hide_internals(client, graded, tutor, monkeypatch):  # noqa: F811
    token, result_id = graded
    with _open(client, token, result_id) as ws:
        ws.receive_json()
        reply = _ask(ws, "모델 오류")
    assert reply["type"] == "error" and "boom" not in reply["detail"]


def test_tutor_http_reply_hides_internals(monkeypatch):
    def broken_model():
        raise RuntimeError(SECRET)

    safe = GuardrailResult(False, "safe", "")
    monkeypatch.setattr(tutor_graph.guardrails, "check_input_safety", lambda _: safe)
    monkeypatch.setattr(tutor_graph, "get_chat_model", broken_model)
    monkeypatch.setattr(tutor_graph, "get_prompt", lambda *_, **__: "p")
    request = TutorChatInput(
        context_text="c", history=[ChatMessage(role="user", content="q")]
    )
    result = asyncio.run(TutorChatAgent().run(request))
    assert result.error and "secret" not in result.error
