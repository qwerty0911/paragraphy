"""채점 SSE 테스트.

1. 실제 채점 그래프를 가짜 LLM·맞춤법으로 돌려 진행 이벤트 순서를 확인한다.
2. SSE 엔드포인트가 이벤트를 흘려보내고, 결과 저장과 사용량 기록을 하는지 확인한다.
"""

import asyncio
import json
from uuid import UUID

import pytest
from agent.usage import UsageCallbackHandler
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from shared.errors import InputBlockedError
from shared.schema.analysis import AnalysisRequest, AnalysisResult
from shared.schema.grammar import GrammarResult
from sqlmodel import Session, select

from backend.orm.models import AIRequests, AnalysisResults
from backend.orm.session import db_engine
from backend.routers.sessions import get_grading_stream

EMPTY_GRAMMAR = GrammarResult(
    origin="답안",
    revised="답안",
    revised_blocks=[],
    whitespace_cleanup_ranges=[],
    revised_sentences=[],
    helps={},
    language="ko",
    tokens_count=1,
)
SCORES = [
    {"criterion": "논리성", "score": 4, "rationale": "근거", "improvement": "방향"}
]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_grading_graph_streams_progress_in_order(monkeypatch):
    from agent import facade
    from agent.graphs import grading
    from agent.nodes.guardrails import GuardrailResult
    from agent.schemas.grading import GradingOutput

    safe = GuardrailResult(False, "safe", "")
    monkeypatch.setattr(grading.guardrails, "check_input_safety", lambda _: safe)
    monkeypatch.setattr(grading.guardrails, "check_direct_writing", lambda _: safe)
    monkeypatch.setattr(grading, "check_spelling", lambda _: EMPTY_GRAMMAR)
    monkeypatch.setattr(grading, "_build_prompt", lambda _: "prompt")

    class FakeModel:
        async def ainvoke(self, _messages, **_kwargs):
            return GradingOutput(criteria_scores=SCORES, overall_comment="좋아요")

    monkeypatch.setattr(grading, "get_structured_model", lambda *_a, **_k: FakeModel())

    request = AnalysisRequest(
        user_answer="답안",
        problem={
            "title": "문제",
            "content": "내용",
            "rubrics": [{"criteria": "논리성", "description": "근거"}],
        },
    )

    async def collect():
        return [event async for event in facade.stream_grading(request)]

    events = asyncio.run(collect())
    kinds = [kind for kind, _ in events]
    # 입력 가드레일은 채점과 병렬로 돌아서 순서는 정해져 있지 않다.
    assert ("stage", "input_checked") in events
    assert "grammar" in kinds
    replicas = [payload for kind, payload in events if kind == "replica"]
    assert replicas == [(1, 3), (2, 3), (3, 3)]
    stages = [payload for kind, payload in events if kind == "stage"]
    assert stages.index("output_checked") > stages.index("grading_done")
    assert kinds[-1] == "result"
    result = events[-1][1]
    assert result.criteria_scores[0].score == 4


def test_spelling_failure_is_reported_in_result(monkeypatch):
    """맞춤법 서버가 죽어도 채점은 끝나고, 검사하지 못했다는 표시가 결과에 남는다."""
    from agent import facade
    from agent.graphs import grading
    from agent.integrations.spelling import SpellingIntegrationError
    from agent.nodes.guardrails import GuardrailResult
    from agent.schemas.grading import GradingOutput

    def broken(_text):
        raise SpellingIntegrationError("서버에 연결할 수 없습니다. APIKEY: koba-secret")

    class FakeModel:
        async def ainvoke(self, _messages, **_kwargs):
            return GradingOutput(criteria_scores=SCORES, overall_comment="좋아요")

    safe = GuardrailResult(False, "safe", "")
    monkeypatch.setattr(grading.guardrails, "check_input_safety", lambda _: safe)
    monkeypatch.setattr(grading.guardrails, "check_direct_writing", lambda _: safe)
    monkeypatch.setattr(grading, "check_spelling", broken)
    monkeypatch.setattr(grading, "_build_prompt", lambda _: "prompt")
    monkeypatch.setattr(grading, "get_structured_model", lambda *_a, **_k: FakeModel())

    request = AnalysisRequest(
        user_answer="답안",
        problem={
            "title": "문제",
            "content": "내용",
            "rubrics": [{"criteria": "논리성", "description": "근거"}],
        },
    )

    async def collect():
        return [event async for event in facade.stream_grading(request)]

    events = asyncio.run(collect())
    [grammar] = [payload for kind, payload in events if kind == "grammar"]
    result = events[-1][1]
    assert grammar.failed and result.grammar_result.failed
    assert result.criteria_scores[0].score == 4
    # 예외 문구에는 API 키가 들어 있을 수 있어 사용자에게 나가면 안 된다.
    assert "koba" not in result.model_dump_json()


async def fake_stream(_request):
    """LLM을 한 번 부르고 진행 이벤트를 흘리는 가짜 채점."""
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage(
                content="ok",
                usage_metadata={
                    "input_tokens": 500,
                    "output_tokens": 100,
                    "total_tokens": 600,
                },
                response_metadata={"model_name": "gpt-5.6-luna"},
            )
        ]
    ).with_config(callbacks=[UsageCallbackHandler(default_model="gpt-5.6-luna")])
    yield "stage", "input_checked"
    yield "grammar", EMPTY_GRAMMAR
    await model.ainvoke("grade")
    yield "replica", (1, 1)
    yield "stage", "grading_done"
    yield (
        "result",
        AnalysisResult(
            grammar_result=EMPTY_GRAMMAR,
            criteria_scores=SCORES,
            overall_comment="좋아요",
        ),
    )


async def failing_stream(_request):
    yield "stage", "input_checked"
    raise InputBlockedError("입력 검증에서 차단됨")


@pytest.fixture
def answer(client):
    from backend import security

    security.signup_limiter.reset()
    token = client.post("/auth/guest").json()["access_token"]
    problem_id = client.get("/problems/", headers=_auth(token)).json()[0]["id"]
    session_id = client.post(
        "/sessions/", json={"problem_id": problem_id}, headers=_auth(token)
    ).json()["id"]
    answer_id = client.post(
        f"/sessions/{session_id}/answers",
        json={"user_answer": "제 답안입니다.", "status": "submitted"},
        headers=_auth(token),
    ).json()["answer_id"]
    return (
        token,
        f"/sessions/{session_id}/answers/{answer_id}/grading/stream",
        answer_id,
    )


def _stream(client, url, token, fn):
    client.app.dependency_overrides[get_grading_stream] = lambda: fn
    try:
        return client.get(url, headers=_auth(token))
    finally:
        client.app.dependency_overrides.pop(get_grading_stream, None)


def test_sse_endpoint_streams_saves_and_meters(client, answer):
    token, url, answer_id = answer
    response = _stream(client, url, token, fake_stream)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"

    events = _parse_sse(response.text)
    names = [name for name, _ in events]
    assert names == [
        "progress",  # started
        "progress",  # input_checked
        "grammar",
        "progress",  # grading 1/1
        "progress",  # grading_done
        "result",
    ]
    assert events[3][1] == {"stage": "grading", "done": 1, "total": 1}
    result = events[-1][1]
    assert result["criteria_scores"][0]["score"] == 4

    with Session(db_engine) as db:
        saved = db.exec(
            select(AnalysisResults).where(AnalysisResults.answer_id == UUID(answer_id))
        ).one()
        user_id = UUID(client.get("/auth/me", headers=_auth(token)).json()["id"])
        [request] = db.exec(
            select(AIRequests).where(AIRequests.user_id == user_id)
        ).all()
    assert str(saved.id) == result["id"]
    # 스트림 안에서 일어난 LLM 호출도 미터링된다.
    assert request.feature == "grading" and request.status == "ok"
    assert request.llm_call_count == 1 and request.input_tokens == 500

    # 다시 채점하면 새 행을 만들지 않고 덮어쓴다.
    again = _parse_sse(_stream(client, url, token, fake_stream).text)
    assert again[-1][1]["id"] == result["id"]


def test_sse_failure_becomes_error_event(client, answer):
    token, url, _ = answer
    events = _parse_sse(_stream(client, url, token, failing_stream).text)
    assert events[-1][0] == "error"
    assert "차단" in events[-1][1]["detail"]


def test_sse_quota_exceeded_is_http_429(client, answer, monkeypatch):
    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "0")
    monkeypatch.setenv("GUEST_AI_DAILY_TOKEN_LIMIT", "1")
    token, url, _ = answer
    assert _stream(client, url, token, fake_stream).status_code == 200
    # 토큰 600개를 썼으니 다음 스트림은 열리기 전에 막힌다.
    blocked = _stream(client, url, token, fake_stream)
    assert blocked.status_code == 429
