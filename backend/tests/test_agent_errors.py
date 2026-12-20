"""AI 차단·실패가 500 대신 알맞은 응답으로 나가는지, 세션 입력 검증이 되는지."""

import importlib
import traceback
from uuid import uuid4

import pytest
from agent.integrations import spelling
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


def test_session_for_missing_problem_is_404(client, token):
    response = client.post(
        "/sessions/", json={"problem_id": str(uuid4())}, headers=_auth(token)
    )
    assert response.status_code == 404


def test_private_problem_is_hidden_from_other_users(client, token):
    problem = client.post(
        "/problems/custom",
        json={"title": "비공개", "content": "내 문제", "rubrics": [{"criteria": "a"}]},
        headers=_auth(token),
    ).json()
    body = {"problem_id": problem["id"]}
    other = client.post("/auth/guest").json()["access_token"]

    assert client.post("/sessions/", json=body, headers=_auth(other)).status_code == 404
    mine = client.post("/sessions/", json=body, headers=_auth(token))
    assert mine.status_code < 300


def test_answer_names(client, token):
    problem_id = client.get("/problems/", headers=_auth(token)).json()[0]["id"]
    session_id = client.post(
        "/sessions/", json={"problem_id": problem_id}, headers=_auth(token)
    ).json()["id"]
    url = f"/sessions/{session_id}/answers"

    def add(name=None):
        body = {"user_answer": "답", "status": "draft", "name": name}
        return client.post(url, json=body, headers=_auth(token))

    assert add("가" * 51).status_code == 422
    first, second = add().json(), add().json()
    update = client.put(
        f"{url}/{second['answer_id']}",
        json={"user_answer": "답", "status": "draft", "name": "가" * 51},
        headers=_auth(token),
    )
    assert update.status_code == 422

    # 1회차를 지워도 남은 2회차와 이름이 겹치지 않는다.
    client.delete(f"{url}/{first['answer_id']}", headers=_auth(token))
    add()
    answers = client.get(f"/sessions/{session_id}", headers=_auth(token)).json()[
        "user_answers"
    ]
    assert [answer["name"] for answer in answers] == ["2회차", "3회차"]


def test_spelling_error_hides_the_api_key(monkeypatch):
    key = "koba-SECRET-KEY"
    monkeypatch.setenv("BAREUN_API_KEY", key)

    class Corrector:
        def __init__(self, *_args, **_kwargs):
            raise PermissionError(f"인증 실패\n> APIKEY: {key}")

    monkeypatch.setattr(spelling, "Corrector", Corrector, raising=False)
    monkeypatch.setattr("bareunpy.Corrector", Corrector)
    with pytest.raises(spelling.SpellingIntegrationError) as caught:
        spelling.check_spelling("답안")

    logged = "".join(traceback.format_exception(caught.value))
    assert "인증 실패" in logged
    assert key not in logged
