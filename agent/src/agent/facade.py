"""Paragraphy 에이전트 패키지의 공개 진입점.

그래프 구현과 상태/출력 스키마는 하위 모듈에 두고, 백엔드가 의존하는 공개 API는
여기서 작은 어댑터 클래스로 제공한다. 따라서 FastAPI 레이어는 LangGraph 상태의
내부 키를 알 필요가 없다.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal, cast, override

from langfuse import observe, propagate_attributes
from shared.errors import AgentError, InputBlockedError
from shared.protocol import (
    AnalysisAgentProtocol,
    RecommendAgentProtocol,
    RubricAgentProtocol,
    SkillReportAgentProtocol,
    TutorChatAgentProtocol,
)
from shared.schema.analysis import AnalysisRequest, AnalysisResult
from shared.schema.grammar import GrammarResult
from shared.schema.recommend import RecommendRequest, RecommendResult
from shared.schema.rubric import Rubric, RubricGenerationRequest, RubricList
from shared.schema.skill_report import WeeklySkillReportOutput, WeeklySkillReportRequest
from shared.schema.tutor import TutorChatInput, TutorChatOutput

from agent.graphs.grading import grading_app
from agent.graphs.recommend import run_recommend
from agent.graphs.rubric import rubric_app
from agent.graphs.skill_report import skill_report_app
from agent.graphs.tutor import tutor_chat_app
from agent.schemas.grading import AnalysisOutput, GradingState
from agent.schemas.rubric import RubricGenerationOutput, RubricState
from agent.schemas.skill_report import SkillReportState
from agent.schemas.tutor import TutorChatState


def _to_backend_rubric_list(output: RubricGenerationOutput) -> RubricList:
    return RubricList(
        rubrics=[
            Rubric(criteria=item.criteria, description=item.description or None)
            for item in output.rubrics
        ]
    )


def _to_backend_analysis_result(output: AnalysisOutput) -> AnalysisResult:
    return AnalysisResult(
        grammar_result=output.grammar_result,
        criteria_scores=[
            score.model_dump(exclude={"max_score"}) for score in output.criteria_scores
        ],
        overall_comment=output.overall_comment,
    )


class RubricAgent(RubricAgentProtocol):
    """루브릭 초안 생성의 백엔드 어댑터."""

    @override
    @observe(name="rubric-request")
    async def run(self, input: RubricGenerationRequest) -> RubricList:
        with propagate_attributes(
            user_id=input.user_identifier,
            trace_name="rubric-request",
            metadata={"agent": "rubric"},
        ):
            result_raw = await rubric_app.ainvoke(RubricState(request=input))
        result = RubricState.model_validate(result_raw)
        if result.blocked:
            raise InputBlockedError(result.error)
        if result.error:
            raise AgentError(result.error)
        return _to_backend_rubric_list(RubricGenerationOutput(rubrics=result.rubrics))


class AnalysisAgent(AnalysisAgentProtocol):
    """문제 객체를 채점 그래프 입력으로 변환하는 백엔드 어댑터."""

    @override
    @observe(name="grading-request")
    async def run(self, input: AnalysisRequest) -> AnalysisResult:
        with propagate_attributes(
            user_id=input.user_identifier,
            session_id=input.session_id,
            trace_name="grading-request",
            metadata={"agent": "grading", "problem_title": input.problem.title},
        ):
            result_raw = await grading_app.ainvoke(GradingState(request=input))
        result = GradingState.model_validate(result_raw)
        if result.input_error:
            raise InputBlockedError(result.input_error)
        if result.error:
            raise AgentError(result.error)
        return _to_backend_analysis_result(
            AnalysisOutput(
                grammar_result=result.grammar_result,
                criteria_scores=result.criteria_scores,
                overall_comment=result.overall_comment or None,
            )
        )


GradingEvent = (
    tuple[Literal["stage"], str]
    | tuple[Literal["grammar"], GrammarResult]
    | tuple[Literal["replica"], tuple[int, int]]
    | tuple[Literal["result"], AnalysisResult]
)

# 진행 상황으로 알릴 노드(그래프 내부 이름 → 공개 단계 이름).
_GRADING_STAGES = {
    "guardrail_input": "input_checked",
    "grammar_agent": "grammar_done",
    "grading_agent": "grading_done",
    "guardrail_output": "output_checked",
}


@observe(name="grading-request", as_type="span")
async def stream_grading(input: AnalysisRequest) -> AsyncIterator[GradingEvent]:
    """SSE 채점 라우트 전용 스트리밍 진입점.

    ``AnalysisAgent.run()``과 같은 그래프를 돌리되, 노드가 끝날 때마다 진행 단계를
    알려 준다. 맞춤법 검사는 채점보다 먼저 끝나므로 결과를 먼저 넘기고, 채점
    복제본이 하나씩 끝날 때마다 ("replica", (끝난 수, 전체 수))를 넘긴다.
    마지막에 ("result", AnalysisResult)를 넘기고, 실패하면 AgentError를 낸다.
    """
    with propagate_attributes(
        user_id=input.user_identifier,
        session_id=input.session_id,
        trace_name="grading-request",
        metadata={
            "agent": "grading",
            "problem_title": input.problem.title,
            "streaming": True,
        },
    ):
        final: GradingState | None = None
        async for mode, payload in grading_app.astream(
            GradingState(request=input), stream_mode=["updates", "custom", "values"]
        ):
            if mode == "updates":
                for node, update in cast(dict[str, dict | None], payload).items():
                    update = update or {}
                    if update.get("error") or update.get("input_error"):
                        continue  # 실패·차단은 마지막 state에서 한 번에 처리한다
                    if node == "grammar_agent" and update.get("grammar_result"):
                        yield "grammar", update["grammar_result"]
                    if node in _GRADING_STAGES:
                        yield "stage", _GRADING_STAGES[node]
            elif mode == "custom":
                event = cast(dict, payload)
                if event.get("type") == "replica":
                    yield "replica", (int(event["done"]), int(event["total"]))
            elif mode == "values":
                final = GradingState.model_validate(payload)

    if final is None:
        raise AgentError("채점 결과가 비어 있습니다.")
    if final.input_error:
        raise InputBlockedError(final.input_error)
    if final.error:
        raise AgentError(final.error)
    yield (
        "result",
        _to_backend_analysis_result(
            AnalysisOutput(
                grammar_result=final.grammar_result,
                criteria_scores=final.criteria_scores,
                overall_comment=final.overall_comment or None,
            )
        ),
    )


class TutorChatAgent(TutorChatAgentProtocol):
    """튜터링 그래프의 백엔드 어댑터."""

    @override
    @observe(name="tutor-chat-request")
    async def run(self, input: TutorChatInput) -> TutorChatOutput:
        with propagate_attributes(
            user_id=input.user_identifier,
            session_id=input.session_id,
            trace_name="tutor-chat-request",
            metadata={"agent": "tutor_chat"},
        ):
            result_raw = await tutor_chat_app.ainvoke(TutorChatState(request=input))
        result = TutorChatState.model_validate(result_raw)
        # 스트리밍 WS 경로는 blocked/error를 별도 메시지 타입으로 구분해 보내지만,
        # 이 non-streaming 어댑터는 TutorChatOutput에 blocked 필드가 없으므로
        # 차단 사유를 error로 승격해 호출자가 조용히 빈 응답을 받지 않게 한다.
        return TutorChatOutput(
            reply=result.reply,
            error=f"입력 검증에서 차단됨 ({result.block_reason})"
            if result.blocked
            # 원래 오류는 chat_responder가 로그로 남긴다. 내부 정보가 섞일 수 있어 싣지 않는다.
            else (
                "답변을 만들지 못했어요. 잠시 후 다시 시도해 주세요."
                if result.error
                else None
            ),
        )


StreamEvent = tuple[Literal["chunk"], str] | tuple[Literal["state"], TutorChatState]


@observe(name="tutor-chat-request", as_type="span")
async def stream_tutor_chat(input: TutorChatInput) -> AsyncIterator[StreamEvent]:
    """WS 라우트 전용 스트리밍 진입점.

    `TutorChatAgent.run()`(non-streaming)과 같은 그래프를 쓰지만, 조각을 실시간으로
    넘겨준다는 점이 다르다. `@observe()`는 async generator를 감지하면 함수가 끝까지
    소비될 때까지 span을 열어두므로(각 `__anext__()`를 보존된 컨텍스트에서 실행)
    `guardrail_input`/`chat_responder` 노드의 span과 LangChain 콜백이 이 span의
    자식으로 기록된다 — non-streaming 경로와 동일한 trace 구조를 얻는다.
    백엔드가 LangGraph 상태의 내부 키를 몰라도 되도록, "custom"(텍스트 조각)은
    ("chunk", str)로, "values"(최종 state 스냅샷)는 ("state", TutorChatState)로
    감싸 넘긴다.
    """
    with propagate_attributes(
        user_id=input.user_identifier,
        session_id=input.session_id,
        trace_name="tutor-chat-request",
        metadata={"agent": "tutor_chat", "streaming": True},
    ):
        async for mode, payload in tutor_chat_app.astream(
            TutorChatState(request=input), stream_mode=["custom", "values"]
        ):
            if mode == "custom":
                yield "chunk", cast(str, payload)
            elif mode == "values":
                yield "state", TutorChatState.model_validate(payload)


class RecommendAgent(RecommendAgentProtocol):
    """키워드 기반 문제 추천(하이브리드 RAG)의 백엔드 어댑터."""

    @override
    @observe(name="recommend-request")
    async def run(self, input: RecommendRequest) -> RecommendResult:
        with propagate_attributes(
            user_id=input.user_identifier,
            session_id=input.session_id,
            trace_name="recommend-request",
            metadata={
                "agent": "recommend",
                "force_generate": input.force_generate,
            },
        ):
            return await run_recommend(input)


class SkillReportAgent(SkillReportAgentProtocol):
    """Persisted grading evidence를 주간 역량 리포트로 변환하는 어댑터."""

    @override
    @observe(name="skill-report-request")
    async def run(self, input: WeeklySkillReportRequest) -> WeeklySkillReportOutput:
        with propagate_attributes(
            user_id=input.user_identifier,
            trace_name="skill-report-request",
            metadata={
                "agent": "skill_report",
                "period_start": input.period_start.isoformat(),
                "period_end": input.period_end.isoformat(),
                "review_answer_ids": [
                    str(review.answer_id) for review in input.reviews
                ],
            },
        ):
            result_raw = await skill_report_app.ainvoke(SkillReportState(request=input))
        result = SkillReportState.model_validate(result_raw)
        if result.blocked:
            raise InputBlockedError(result.error)
        if result.error or result.report is None:
            raise AgentError(result.error or "주간 리포트 결과가 비어 있습니다.")
        return result.report


__all__ = [
    "AnalysisAgent",
    "RecommendAgent",
    "RubricAgent",
    "SkillReportAgent",
    "TutorChatAgent",
    "stream_grading",
    "stream_tutor_chat",
]
