"""AI 사용량 미터링·일일 한도 테스트.

실제 LLM 대신 LangChain의 가짜 채팅 모델에 미터링 콜백을 붙여, 그래프가 모델을
부르는 것과 같은 경로(콜백 → ContextVar 수집기 → DB)를 그대로 검증한다.
"""

from uuid import UUID

import pytest
from agent.usage import LLMCallUsage, UsageCallbackHandler, collect_usage
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from shared.schema.rubric import Rubric, RubricList
from sqlmodel import Session, select

from backend.depends import get_rubric_agent
from backend.orm.models import AIRequests, LLMCalls
from backend.orm.session import db_engine
from backend.services import ai_usage

USAGE = {
    "input_tokens": 1_000,
    "output_tokens": 200,
    "total_tokens": 1_200,
    "input_token_details": {"cache_read": 400},
    "output_token_details": {"reasoning": 50},
}


def _fake_model(calls: int = 1):
    message = AIMessage(
        content="ok",
        usage_metadata=USAGE,
        response_metadata={"model_name": "gpt-5.6-luna-2026-10-01"},
    )
    return FakeMessagesListChatModel(responses=[message] * calls).with_config(
        callbacks=[UsageCallbackHandler(default_model="fallback-model")]
    )


class FakeRubricAgent:
    """LLM을 두 번 부르는 척하는 루브릭 에이전트(가드레일 + 생성)."""

    async def run(self, input):
        model = _fake_model(calls=2)
        await model.ainvoke("guardrail")
        await model.ainvoke("generate")
        return RubricList(rubrics=[Rubric(criteria="논리성", description="근거")])


class FailingRubricAgent:
    async def run(self, input):
        await _fake_model().ainvoke("guardrail")
        raise RuntimeError("LLM 응답 파싱 실패")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _guest_token(client) -> str:
    from backend import security

    security.signup_limiter.reset()
    return client.post("/auth/guest").json()["access_token"]


@pytest.fixture
def fake_agent(client):
    client.app.dependency_overrides[get_rubric_agent] = FakeRubricAgent
    yield
    client.app.dependency_overrides.pop(get_rubric_agent, None)


def test_callback_collects_tokens_latency_and_model():
    model = _fake_model()
    with collect_usage() as collector:
        model.invoke("hi")
    [call] = collector.calls
    assert call.model == "gpt-5.6-luna-2026-10-01"
    assert (call.input_tokens, call.cached_input_tokens) == (1_000, 400)
    assert (call.output_tokens, call.reasoning_tokens) == (200, 50)
    assert call.ok and call.latency_ms >= 0

    # 수집기 밖에서는 아무것도 쌓지 않는다(평가 스크립트 등).
    model.invoke("hi")
    assert len(collector.calls) == 1


def test_cost_uses_cached_price_and_snapshot_prefix():
    call = LLMCallUsage(
        model="gpt-5.6-luna-2026-10-01",
        input_tokens=1_000_000,
        cached_input_tokens=400_000,
        output_tokens=100_000,
    )
    # 0.6M * $0.20 + 0.4M * $0.02 + 0.1M * $1.20
    assert ai_usage.estimate_cost_usd(call) == pytest.approx(0.12 + 0.008 + 0.12)
    assert ai_usage.estimate_cost_usd(LLMCallUsage(model="unknown")) is None


def test_endpoint_records_request_and_calls(client, fake_agent):
    token = _guest_token(client)
    response = client.post(
        "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
    )
    assert response.status_code == 200, response.text

    user_id = UUID(client.get("/auth/me", headers=_auth(token)).json()["id"])
    with Session(db_engine) as session:
        [request] = session.exec(
            select(AIRequests).where(AIRequests.user_id == user_id)
        ).all()
        calls = session.exec(
            select(LLMCalls).where(LLMCalls.request_id == request.id)
        ).all()
    assert request.feature == "rubric"
    assert request.status == "ok"
    assert request.llm_call_count == 2 and len(calls) == 2
    assert request.input_tokens == 2_000 and request.output_tokens == 400
    assert request.cost_usd == pytest.approx(
        2 * (600 * 0.2 + 400 * 0.02 + 200 * 1.2) / 1e6
    )
    assert request.latency_ms is not None

    usage = client.get("/usage/me", headers=_auth(token)).json()
    assert usage["today"]["requests_used"] == 1
    assert usage["today"]["tokens_used"] == 2_400
    assert usage["today"]["requests_limit"] == 15
    [feature] = usage["by_feature"]
    assert feature["feature"] == "rubric" and feature["requests"] == 1


def test_daily_request_quota_returns_429(client, fake_agent, monkeypatch):
    monkeypatch.setenv("GUEST_AI_DAILY_LIMIT", "2")
    token = _guest_token(client)
    codes = [
        client.post(
            "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
        ).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    blocked = client.post(
        "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
    )
    assert "하루 2회" in blocked.json()["detail"]
    assert int(blocked.headers["retry-after"]) > 0


def test_daily_token_quota_returns_429(client, fake_agent, monkeypatch):
    monkeypatch.setenv("GUEST_AI_DAILY_TOKEN_LIMIT", "2000")
    token = _guest_token(client)
    first = client.post(
        "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
    )
    assert first.status_code == 200  # 2,400 토큰 사용 → 다음 요청부터 막힘
    second = client.post(
        "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
    )
    assert second.status_code == 429
    assert "토큰" in second.json()["detail"]


def test_failed_request_still_records_cost(client):
    client.app.dependency_overrides[get_rubric_agent] = FailingRubricAgent
    try:
        token = _guest_token(client)
        with pytest.raises(RuntimeError):
            client.post(
                "/problems/rubric-gen", json={"content": "문제"}, headers=_auth(token)
            )
    finally:
        client.app.dependency_overrides.pop(get_rubric_agent, None)

    user_id = UUID(client.get("/auth/me", headers=_auth(token)).json()["id"])
    with Session(db_engine) as session:
        [request] = session.exec(
            select(AIRequests).where(AIRequests.user_id == user_id)
        ).all()
    assert request.status == "error"
    assert "파싱 실패" in request.error
    assert request.llm_call_count == 1 and request.cost_usd > 0


def test_failure_before_any_llm_call_is_not_counted(client):
    """LLM을 부르기 전에 끝난 실패(404 등)는 비용이 없으니 한도에서 빠진다."""
    token = _guest_token(client)
    user_id = UUID(client.get("/auth/me", headers=_auth(token)).json()["id"])
    missing = "00000000-0000-0000-0000-000000000000"
    response = client.get(
        f"/sessions/{missing}/answers/{missing}/grading", headers=_auth(token)
    )
    assert response.status_code in (403, 404)
    with Session(db_engine) as session:
        rows = session.exec(
            select(AIRequests).where(AIRequests.user_id == user_id)
        ).all()
    assert rows == []


def test_collects_through_langgraph_sync_and_async_nodes():
    """그래프 노드는 별도 스레드·태스크에서 돌아도 같은 수집기에 쌓여야 한다."""
    import asyncio
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class State(TypedDict, total=False):
        s: bool
        a: bool

    def sync_node(state: State) -> State:  # 스레드풀에서 실행된다
        _fake_model().invoke("a")
        return {"s": True}

    async def async_node(state: State) -> State:
        await _fake_model().ainvoke("b")
        return {"a": True}

    graph = StateGraph(State)
    graph.add_node("s", sync_node)
    graph.add_node("a", async_node)
    graph.add_edge(START, "s")
    graph.add_edge(START, "a")  # 병렬 실행
    graph.add_edge("s", END)
    graph.add_edge("a", END)
    app = graph.compile()

    async def run():
        with collect_usage() as collector:
            async for _ in app.astream({}):
                pass
        return collector

    collector = asyncio.run(run())
    assert len(collector.calls) == 2
