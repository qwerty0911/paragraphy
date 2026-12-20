"""채점 결과 저장과 SSE 포맷 등, 라우터와 워커가 같이 쓰는 채점 도우미."""

import json
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import BaseModel
from shared.schema.analysis import AnalysisRequest, AnalysisResult
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from backend.orm.crud import CRUDAnalysisResult
from backend.orm.models import AnalysisSessions, UserAnswers
from backend.schema.analysis_result.input import (
    AnalysisResultCreate,
    AnalysisResultUpdate,
)
from backend.schema.analysis_result.public import AnalysisResultPublic


def build_grading_request(
    db: Session, session_id: UUID, answer_id: UUID
) -> AnalysisRequest | None:
    """DB에서 답안·문제·루브릭을 읽어 채점 입력을 만든다. 없으면 None."""
    analysis_session = db.get(AnalysisSessions, session_id)
    answer = db.get(UserAnswers, answer_id)
    if analysis_session is None or answer is None or answer.session_id != session_id:
        return None
    return AnalysisRequest(
        user_answer=answer.user_answer,
        problem=analysis_session.problem,
        user_identifier=str(analysis_session.user_id),
        session_id=str(session_id),
    )


def save_grading(
    analysis_result_db: CRUDAnalysisResult, answer_id: UUID, res: AnalysisResult
) -> AnalysisResultPublic:
    """채점 결과를 저장한다. 다시 채점하면 기존 결과를 덮어쓴다."""
    existing = analysis_result_db.get_by_answer(answer_id)
    if existing is None:
        try:
            created = analysis_result_db.create(
                AnalysisResultCreate(answer_id=answer_id, **res.model_dump())
            )
            return AnalysisResultPublic.model_validate(created)
        except IntegrityError:
            # 같은 답안의 다른 채점이 방금 먼저 저장했다. 새 행 대신 그 행을 덮어쓴다.
            analysis_result_db.rollback()
            existing = analysis_result_db.get_by_answer(answer_id)
            if existing is None:
                raise
    updated = analysis_result_db.update(
        existing.id, AnalysisResultUpdate(**res.model_dump())
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis result not found.",
        )
    return AnalysisResultPublic.model_validate(updated)


def sse(event: str, data: object) -> str:
    """Server-Sent Events 한 건. data는 JSON 한 줄로 보낸다."""
    if isinstance(data, BaseModel):
        payload = data.model_dump_json()
    else:
        payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


# ---- async 경로(SSE, 워커)용: 새 세션을 열어 스레드에서 돌린다 ----------------------


def load_grading_request(session_id: UUID, answer_id: UUID) -> AnalysisRequest | None:
    from backend.orm.session import db_engine

    with Session(db_engine) as db:
        return build_grading_request(db, session_id, answer_id)


def save_grading_new_session(
    answer_id: UUID, res: AnalysisResult
) -> AnalysisResultPublic:
    from backend.orm.session import db_engine

    with Session(db_engine) as db:
        return save_grading(CRUDAnalysisResult(db), answer_id, res)
