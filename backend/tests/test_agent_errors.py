"""AI 차단·실패가 500 대신 알맞은 응답으로 나가는지."""

import importlib

import pytest
from agent.nodes.guardrails import GuardrailResult
from test_grading_stream import _auth


@pytest.fixture
def token(client):
    from backend import security

    security.signup_limiter.reset()
    return client.post("/auth/guest").json()["access_token"]


def _guardrail(monkeypatch, graph, flagged):
    verdict = GuardrailResult(flagged, "prompt_injection", "지시 변경 시도")
    monkeypatch.setattr(graph.guardrails, "check_input_safety", lambda _: verdict)


def _broken_model(*_args, **_kwargs):
    raise RuntimeError("secret-internal-host refused")


CASES = [
    ("recommend", "/problems/recommend", {"keyword": "k", "force_generate": True}),
    ("rubric", "/problems/rubric-gen", {"content": "문제 본문"}),
]


@pytest.mark.parametrize(("graph_name", "url", "body"), CASES)
def test_blocked_input_is_422_with_the_reason(
    client, token, monkeypatch, graph_name, url, body
):
    graph = importlib.import_module(f"agent.graphs.{graph_name}")
    _guardrail(monkeypatch, graph, flagged=True)
    response = client.post(url, json=body, headers=_auth(token))
    assert response.status_code == 422
    assert "지시 변경 시도" in response.json()["detail"]


@pytest.mark.parametrize(("graph_name", "url", "body"), CASES)
def test_failed_generation_is_503_without_internals(
    client, token, monkeypatch, graph_name, url, body
):
    graph = importlib.import_module(f"agent.graphs.{graph_name}")
    _guardrail(monkeypatch, graph, flagged=False)
    monkeypatch.setattr(graph, "get_structured_model", _broken_model)
    response = client.post(url, json=body, headers=_auth(token))
    assert response.status_code == 503
    assert "secret-internal-host" not in response.text
    assert "다시 시도" in response.json()["detail"]
