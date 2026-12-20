"""튜터 대화의 DB 작업.

WebSocket은 창이 열려 있는 동안 계속 살아 있고, 답변 하나도 LLM을 기다리느라 오래 걸린다.
그동안 DB 세션을 붙잡으면 열린 창 수만큼 커넥션이 묶여 풀이 바닥난다. 그래서 함수마다
세션을 새로 열고 바로 닫는다. 동기 함수이므로 async 라우트에서는 ``asyncio.to_thread``로 부른다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from shared.schema.tutor import ChatMessage
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from backend.orm.crud import CRUDChatMessage, CRUDChatSession
from backend.orm.models import AnalysisResults, ChatSessions, Users
from backend.orm.session import db_engine
from backend.schema.analysis_result.response import (
    AnalysisResultPublicWithProblemAnswer,
)
from backend.schema.chat_message.input import ChatMessageCreate
from backend.schema.chat_session.input import ChatSessionCreate
from backend.schema.problem.response import ProblemPublicWithRubrics
from backend.schema.user_answer.public import UserAnswerPublic


class TutorChatError(Exception):
    """대화를 열 수 없는 이유. ``status``는 HTTP 상태 코드다."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True, slots=True)
class TutorChat:
    """세션을 닫은 뒤에도 쓸 수 있게 값으로 꺼내 둔 대화 정보."""

    chat_id: UUID
    user_id: UUID
    session_id: UUID
    context_text: str
    messages: list[ChatMessage]


def open_chat(user_id: UUID | None, result_id: UUID) -> TutorChat:
    """권한을 확인하고 대화를 연다(없으면 만든다). 열 수 없으면 ``TutorChatError``."""
    with Session(db_engine) as db:
        user = db.get(Users, user_id) if user_id is not None else None
        if user is None:
            raise TutorChatError(401, "인증 토큰이 올바르지 않습니다.")
        result = db.get(AnalysisResults, result_id)
        if result is None:
            raise TutorChatError(404, "채점 결과를 찾을 수 없습니다.")
        analysis_session = result.user_answer.analysis_session
        if analysis_session.user_id != user.id:
            raise TutorChatError(403, "이 채점 결과에 접근할 권한이 없습니다.")

        chat_session = _get_or_create_session(db, result)
        context = AnalysisResultPublicWithProblemAnswer(
            grammar_result=result.grammar_result,
            criteria_scores=result.criteria_scores,
            overall_comment=result.overall_comment,
            problem=ProblemPublicWithRubrics.model_validate(analysis_session.problem),
            user_answer=UserAnswerPublic.model_validate(result.user_answer),
        )
        return TutorChat(
            chat_id=chat_session.id,
            user_id=user.id,
            session_id=analysis_session.id,
            context_text=context.model_dump_json(),
            messages=[
                ChatMessage(role=message.role, content=message.content)
                for message in chat_session.chat_messages
            ],
        )


def _get_or_create_session(db: Session, result: AnalysisResults) -> ChatSessions:
    if result.chat_session is not None:
        return result.chat_session
    try:
        return CRUDChatSession(db).create(ChatSessionCreate(result_id=result.id))
    except IntegrityError:
        # 창 두 개가 동시에 처음 열렸다. 먼저 만들어진 대화를 같이 쓴다.
        db.rollback()
        db.refresh(result)
        if result.chat_session is None:
            raise
        return result.chat_session


def save_message(chat_id: UUID, role: str, content: str) -> None:
    with Session(db_engine) as db:
        CRUDChatMessage(db).create(
            ChatMessageCreate(chat_id=chat_id, role=role, content=content)
        )


def answered_turns(messages: Sequence[ChatMessage]) -> list[ChatMessage]:
    """답변이 달린 질문과 그 답변만 남긴다. 모델에는 이것만 넘긴다.

    입력 가드레일은 새로 들어온 질문만 검사한다. 예전에는 차단된 질문도 저장했기 때문에,
    이력을 그대로 넘기면 차단된 문장이 다음 질문 때 모델에 들어간다.
    """
    turns: list[ChatMessage] = []
    question: ChatMessage | None = None
    for message in messages:
        if message.role == "user":
            question = message
        elif question is not None and message.content.strip():
            turns += [question, message]
            question = None
    return turns
