import json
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
from sqlmodel import Session

from backend.depends import (
    AnalysisAgentDep,
    AnalysisResultDBDep,
    AnalysisSessionDBDep,
    ChatMessageDBDep,
    ChatSessionDBDep,
    UserAnswerDBDep,
    UserUUIDDep,
    ai_metered,
)
from backend.orm.crud import CRUDAnalysisResult
from backend.orm.models import AnalysisSessions
from backend.orm.session import db_engine
from backend.schema.analysis_result.input import (
    AnalysisResultCreate,
    AnalysisResultUpdate,
)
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
):
    existing = analysis_session_db.get_by_user_and_problem(user_id, request.problem_id)
    if existing:
        return existing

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


@router.post("/{session_id}/answers")
def insert_session_answer(
    session_id: UUID,
    req: InsertUserAnswerRequest,
    user_answer_db: UserAnswerDBDep,
    session: ValidSessionDep,
) -> UpsertResult:
    round_no = len(session.user_answers) + 1
    name = req.name.strip() if req.name and req.name.strip() else f"{round_no}회차"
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
    res = await agent.run(
        AnalysisRequest(
            user_answer=user_answer.user_answer,
            problem=session.problem,
            user_identifier=str(session.user_id),
            session_id=str(session_id),
        )
    )
    return _save_grading(analysis_result_db, answer_id, res)


def _save_grading(
    analysis_result_db: CRUDAnalysisResult, answer_id: UUID, res: AnalysisResult
) -> AnalysisResultPublic:
    """채점 결과를 저장한다. 다시 채점하면 기존 결과를 덮어쓴다."""
    existing = analysis_result_db.get_by_answer(answer_id)
    if existing is not None:
        updated = analysis_result_db.update(
            existing.id, AnalysisResultUpdate(**res.model_dump())
        )
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Analysis result not found.",
            )
        return AnalysisResultPublic.model_validate(updated)
    res_db = analysis_result_db.create(
        AnalysisResultCreate(answer_id=answer_id, **res.model_dump())
    )
    return AnalysisResultPublic.model_validate(res_db)


def _sse(event: str, data: object) -> str:
    """Server-Sent Events 한 건. data는 JSON 한 줄로 보낸다."""
    if isinstance(data, BaseModel):
        payload = data.model_dump_json()
    else:
        payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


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
    # 한도 초과는 스트림을 열기 전에 HTTP 429로 돌려준다.
    with Session(db_engine) as db:
        ai_usage.ensure_quota(db, user_id)

    # 스트림은 이 함수가 반환된 뒤에 돌기 때문에, 요청 범위의 DB 세션에 묶인 ORM
    # 객체는 여기서 미리 값으로 꺼내 둔다.
    grading_request = AnalysisRequest(
        user_answer=user_answer.user_answer,
        problem=session.problem,
        user_identifier=str(session.user_id),
        session_id=str(session_id),
    )

    async def events() -> AsyncIterator[str]:
        try:
            async with ai_usage.track_ai_request(user_id, "grading"):
                yield _sse("progress", {"stage": "started"})
                result: AnalysisResult | None = None
                async for kind, payload in run_grading(grading_request):
                    if kind == "stage":
                        yield _sse("progress", {"stage": payload})
                    elif kind == "replica":
                        done, total = payload
                        yield _sse(
                            "progress",
                            {"stage": "grading", "done": done, "total": total},
                        )
                    elif kind == "grammar":
                        yield _sse("grammar", payload)
                    elif kind == "result":
                        result = payload
                if result is None:
                    raise ValueError("채점 결과가 비어 있습니다.")
                with Session(db_engine) as db:
                    saved = _save_grading(CRUDAnalysisResult(db), answer_id, result)
                yield _sse("result", saved)
        except HTTPException as exc:
            yield _sse("error", {"status": exc.status_code, "detail": exc.detail})
        except Exception as exc:  # 스트림이 열린 뒤라 HTTP 상태로는 못 알린다
            logger.exception("SSE 채점 실패")
            yield _sse("error", {"status": 500, "detail": f"채점에 실패했어요: {exc}"})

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
