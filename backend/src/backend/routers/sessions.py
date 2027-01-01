import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from agent.facade import GradingEvent, stream_grading
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from shared.schema.analysis import AnalysisRequest, AnalysisResult
from sqlalchemy.exc import IntegrityError

from backend.depends import (
    AnalysisAgentDep,
    AnalysisResultDBDep,
    AnalysisSessionDBDep,
    ChatMessageDBDep,
    ChatSessionDBDep,
    ProblemDBDep,
    RequestDBDep,
    UserAnswerDBDep,
    UserUUIDDep,
    ai_metered,
)
from backend.errors import GRADING_FAILED, public_detail
from backend.limits import ensure_gradable_length
from backend.orm.models import AnalysisSessions, UserAnswers
from backend.schema.analysis_result.public import AnalysisResultPublic
from backend.schema.analysis_session.input import (
    AnalysisSessionCreate,
    AnalysisSessionRequest,
)
from backend.schema.analysis_session.response import (
    AnalysisSessionPublicWithProblemAnswer,
)
from backend.schema.user_answer.input import (
    InsertUserAnswerRequest,
    RenameUserAnswerRequest,
    UpdateUserAnswerRequest,
    UserAnswerCreate,
    UserAnswerUpdate,
)
from backend.services import ai_usage
from backend.services.deletion import delete_answer_cascade, delete_session_cascade
from backend.services.grading import save_grading, save_grading_new_session, sse

logger = logging.getLogger(__name__)

GradingStreamFn = Callable[[AnalysisRequest], AsyncIterator[GradingEvent]]

router = APIRouter(
    prefix="/sessions",
    tags=["sessions"],
)


def valid_user_session(
    session_id: UUID, user_id: UserUUIDDep, analysis_session_db: AnalysisSessionDBDep
):
    session = analysis_session_db.get(session_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    if session.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to access this session.",
        )
    return session


ValidSessionDep = Annotated[AnalysisSessions, Depends(valid_user_session)]


class ProblemListQuery(BaseModel):
    user_id: UUID
    created_by_user: bool | None


@router.post("/", response_model=AnalysisSessionPublicWithProblemAnswer)
def create_session(
    user_id: UserUUIDDep,
    request: AnalysisSessionRequest,
    analysis_session_db: AnalysisSessionDBDep,
    problem_db: ProblemDBDep,
):
    existing = analysis_session_db.get_by_user_and_problem(user_id, request.problem_id)
    if existing:
        return existing

    problem = problem_db.get(request.problem_id)
    # 남의 비공개 문제는 있는지도 알리지 않는다(삭제 API와 같은 규칙).
    if problem is None or (problem.created_by_user and problem.user_id != user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문제를 찾을 수 없어요. 삭제됐을 수 있어요.",
        )

    try:
        return analysis_session_db.create(
            AnalysisSessionCreate(user_id=user_id, problem_id=request.problem_id)
        )
    except IntegrityError:
        # The unique constraint handles two simultaneous requests. Return the
        # session created by the competing request instead of leaking a 500.
        analysis_session_db.rollback()
        existing = analysis_session_db.get_by_user_and_problem(
            user_id, request.problem_id
        )
        if existing:
            return existing
        raise


class UpsertResult(BaseModel):
    answer_id: UUID
    name: str | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=ZoneInfo("Asia/Seoul"))
    )


class RenameResult(BaseModel):
    answer_id: UUID
    name: str


@router.put("/{session_id}/answers/{answer_id}")
def update_session_answer(
    session_id: UUID,
    answer_id: UUID,
    req: UpdateUserAnswerRequest,
    user_answer_db: UserAnswerDBDep,
    session: ValidSessionDep,
) -> UpsertResult:
    answer = user_answer_db.get(answer_id)
    if not answer or answer.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer not found.",
        )

    update_fields = {"user_answer": req.user_answer, "status": req.status}
    if req.name and req.name.strip():
        update_fields["name"] = req.name.strip()
    updated = user_answer_db.update(answer_id, UserAnswerUpdate(**update_fields))
    assert updated is not None

    return UpsertResult(
        answer_id=answer_id, name=updated.name, created_at=updated.created_at
    )


def _next_round_name(answers: list[UserAnswers]) -> str:
    """아직 쓰지 않은 "N회차". 중간 회차를 지운 뒤에도 같은 이름이 둘 생기지 않는다."""
    used = {answer.name for answer in answers}
    number = len(answers) + 1
    while f"{number}회차" in used:
        number += 1
    return f"{number}회차"


@router.post("/{session_id}/answers")
def insert_session_answer(
    session_id: UUID,
    req: InsertUserAnswerRequest,
    user_answer_db: UserAnswerDBDep,
    session: ValidSessionDep,
) -> UpsertResult:
    name = (req.name or "").strip() or _next_round_name(session.user_answers)
    new_answer = user_answer_db.create(
        UserAnswerCreate(
            session_id=session_id,
            user_answer=req.user_answer,
            status=req.status,
            name=name,
        )
    )

    return UpsertResult(
        answer_id=new_answer.id, name=new_answer.name, created_at=new_answer.created_at
    )


@router.patch("/{session_id}/answers/{answer_id}/name")
def rename_session_answer(
    session_id: UUID,
    answer_id: UUID,
    req: RenameUserAnswerRequest,
    user_answer_db: UserAnswerDBDep,
    session: ValidSessionDep,
) -> RenameResult:
    answer = user_answer_db.get(answer_id)
    if not answer or answer.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer not found.",
        )

    updated = user_answer_db.update(answer_id, UserAnswerUpdate(name=req.name))
    assert updated is not None
    return RenameResult(answer_id=answer_id, name=updated.name)


@router.delete(
    "/{session_id}/answers/{answer_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_session_answer(
    session_id: UUID,
    answer_id: UUID,
    user_answer_db: UserAnswerDBDep,
    analysis_result_db: AnalysisResultDBDep,
    chat_session_db: ChatSessionDBDep,
    chat_message_db: ChatMessageDBDep,
    session: ValidSessionDep,
):
    answer = user_answer_db.get(answer_id)
    if not answer or answer.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer not found.",
        )

    delete_answer_cascade(
        answer, analysis_result_db, chat_session_db, chat_message_db, user_answer_db
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: UUID,
    user_answer_db: UserAnswerDBDep,
    analysis_result_db: AnalysisResultDBDep,
    chat_session_db: ChatSessionDBDep,
    chat_message_db: ChatMessageDBDep,
    analysis_session_db: AnalysisSessionDBDep,
    session: ValidSessionDep,
):
    delete_session_cascade(
        session, analysis_result_db, chat_session_db, chat_message_db, user_answer_db
    )
    analysis_session_db.delete(session_id)


@router.get(
    "/{session_id}/answers/{answer_id}/grading",
    dependencies=[ai_metered("grading")],
)
async def analysis_answer(
    session_id: UUID,
    answer_id: UUID,
    session: ValidSessionDep,
    user_answer_db: UserAnswerDBDep,
    analysis_result_db: AnalysisResultDBDep,
    agent: AnalysisAgentDep,
) -> AnalysisResultPublic:
    user_answer = user_answer_db.get(answer_id)
    if not user_answer or user_answer.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer not found.",
        )
    ensure_gradable_length(user_answer.user_answer)
    res = await agent.run(
        AnalysisRequest(
            user_answer=user_answer.user_answer,
            problem=session.problem,
            user_identifier=str(session.user_id),
            session_id=str(session_id),
        )
    )
    return save_grading(analysis_result_db, answer_id, res)


def get_grading_stream() -> GradingStreamFn:
    return stream_grading


GradingStreamDep = Annotated[GradingStreamFn, Depends(get_grading_stream)]


@router.get("/{session_id}/answers/{answer_id}/grading/stream")
def analysis_answer_stream(
    session_id: UUID,
    answer_id: UUID,
    user_id: UserUUIDDep,
    session: ValidSessionDep,
    user_answer_db: UserAnswerDBDep,
    run_grading: GradingStreamDep,
    request_db: RequestDBDep,
) -> StreamingResponse:
    """채점을 SSE로 스트리밍한다.

    채점 결과는 구조화된 JSON이라 토큰 단위로 흘려도 보여 줄 게 없다. 대신
    그래프의 진행 단계(입력 검사 → 맞춤법 → 채점 복제본 n/3 → 출력 검사)를 보내고,
    채점보다 먼저 끝나는 맞춤법 결과는 도착하는 대로 보낸다.

    이벤트: ``progress`` {stage, done?, total?} · ``grammar`` GrammarResult ·
    ``result`` AnalysisResultPublic · ``error`` {detail}
    """
    user_answer = user_answer_db.get(answer_id)
    if not user_answer or user_answer.session_id != session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Answer not found.",
        )
    ensure_gradable_length(user_answer.user_answer)
    # 한도 초과는 스트림을 열기 전에 HTTP 429로 돌려준다.
    # 요청 세션을 그대로 쓴다. 새 세션을 열면 요청 하나가 커넥션 두 개를 잡고, 동시 요청이
    # 많으면 서로 두 번째 커넥션을 기다리다 풀이 막힌다(부하 테스트에서 확인).
    ai_usage.ensure_quota(request_db, user_id, "grading")

    # 스트림은 이 함수가 반환된 뒤에 돌기 때문에, 요청 범위의 DB 세션에 묶인 ORM
    # 객체는 여기서 미리 값으로 꺼내 둔다.
    grading_request = AnalysisRequest(
        user_answer=user_answer.user_answer,
        problem=session.problem,
        user_identifier=str(session.user_id),
        session_id=str(session_id),
    )
    request_db.close()  # 스트림 동안 커넥션을 붙잡지 않는다

    async def events() -> AsyncIterator[str]:
        try:
            async with ai_usage.track_ai_request(user_id, "grading"):
                yield sse("progress", {"stage": "started"})
                result: AnalysisResult | None = None
                async for kind, payload in run_grading(grading_request):
                    if kind == "stage":
                        yield sse("progress", {"stage": payload})
                    elif kind == "replica":
                        done, total = payload
                        yield sse(
                            "progress",
                            {"stage": "grading", "done": done, "total": total},
                        )
                    elif kind == "grammar":
                        yield sse("grammar", payload)
                    elif kind == "result":
                        result = payload
                if result is None:
                    raise ValueError("채점 결과가 비어 있습니다.")
                saved = await asyncio.to_thread(
                    save_grading_new_session, answer_id, result
                )
                yield sse("result", saved)
        except HTTPException as exc:
            yield sse("error", {"status": exc.status_code, "detail": exc.detail})
        except Exception as exc:  # 스트림이 열린 뒤라 HTTP 상태로는 못 알린다
            logger.exception("SSE 채점 실패")
            yield sse(
                "error", {"status": 500, "detail": public_detail(exc, GRADING_FAILED)}
            )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # nginx 등 프록시가 이벤트를 모아 두지 않고 바로 흘려보내게 한다.
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/", response_model=list[AnalysisSessionPublicWithProblemAnswer])
def get_session_list(user_id: UserUUIDDep, session_db: AnalysisSessionDBDep):
    return [
        AnalysisSessionPublicWithProblemAnswer.model_validate(session)
        for session in session_db.get_by_user(user_id)
    ]


@router.get("/{session_id}", response_model=AnalysisSessionPublicWithProblemAnswer)
def get_session(session_id: UUID, session: ValidSessionDep):
    return AnalysisSessionPublicWithProblemAnswer.model_validate(session)
