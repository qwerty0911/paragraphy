"""채점 그래프 구조 테스트: 입력 가드레일 병렬화.

LLM 대신 지연만 흉내 내는 가짜를 넣어, 병렬 모드에서 가드레일 시간이 임계 경로에서
빠지는지, 차단된 입력의 채점 결과가 버려지는지 확인한다.
"""

import asyncio
import time

import pytest
from shared.schema.analysis import AnalysisRequest
from test_grading_stream import EMPTY_GRAMMAR, SCORES

GUARD_S = 0.3
GRADING_S = 0.4

REQUEST = AnalysisRequest(
    user_answer="답안",
    problem={
        "title": "문제",
        "content": "내용",
        "rubrics": [{"criteria": "논리성", "description": "근거"}],
    },
)


@pytest.fixture
def fake_llm(monkeypatch):
    from agent.graphs import grading
    from agent.nodes.guardrails import GuardrailResult
    from agent.schemas.grading import GradingOutput

    calls = {"grading": 0, "flag_input": False}

    def input_safety(_text):
        time.sleep(GUARD_S)  # 가드레일은 동기 호출(스레드에서 돈다)
        if calls["flag_input"]:
            return GuardrailResult(True, "prompt_injection", "지시 무시 시도")
        return GuardrailResult(False, "safe", "")

    def direct_writing(_scores):
        time.sleep(GUARD_S)
        return GuardrailResult(False, "safe", "")

    class FakeModel:
        async def ainvoke(self, _messages, **_kwargs):
            calls["grading"] += 1
            await asyncio.sleep(GRADING_S)
            return GradingOutput(criteria_scores=SCORES, overall_comment="좋아요")

    monkeypatch.setattr(grading.guardrails, "check_input_safety", input_safety)
    monkeypatch.setattr(grading.guardrails, "check_direct_writing", direct_writing)
    monkeypatch.setattr(grading, "check_spelling", lambda _: EMPTY_GRAMMAR)
    monkeypatch.setattr(grading, "_build_prompt", lambda _: "prompt")
    monkeypatch.setattr(grading, "get_structured_model", lambda *_a, **_k: FakeModel())
    return calls


def _run(parallel: bool, monkeypatch) -> tuple[float, list]:
    from agent import facade
    from agent.graphs.grading import build_grading_graph

    monkeypatch.setattr(
        facade, "grading_app", build_grading_graph(parallel_guardrail=parallel)
    )

    async def collect():
        return [event async for event in facade.stream_grading(REQUEST)]

    started = time.perf_counter()
    events = asyncio.run(collect())
    return time.perf_counter() - started, events


def test_parallel_guardrail_removes_one_llm_round_trip(fake_llm, monkeypatch):
    sequential, seq_events = _run(False, monkeypatch)
    parallel, par_events = _run(True, monkeypatch)
    # 순차: 가드레일 + 채점 + 가드레일, 병렬: max(가드레일, 채점) + 가드레일
    assert sequential == pytest.approx(GUARD_S * 2 + GRADING_S, abs=0.15)
    assert parallel == pytest.approx(GUARD_S + GRADING_S, abs=0.15)
    assert sequential - parallel > GUARD_S * 0.7
    # 결과는 같다.
    assert seq_events[-1][1].criteria_scores == par_events[-1][1].criteria_scores
    assert ("stage", "input_checked") in par_events


@pytest.mark.parametrize("parallel", [False, True])
def test_flagged_input_never_returns_a_result(fake_llm, monkeypatch, parallel):
    fake_llm["flag_input"] = True
    with pytest.raises(ValueError, match="입력 검증에서 차단됨"):
        _run(parallel, monkeypatch)
    # 순차는 채점을 아예 안 부르고, 병렬은 부르지만 결과를 버린다.
    assert fake_llm["grading"] == (3 if parallel else 0)
