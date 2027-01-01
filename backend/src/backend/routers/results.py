import asyncio
import logging
from typing import Annotated
from uuid import UUID

from agent.facade import stream_tutor_chat
from agent.schemas.tutor import TutorChatState
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from pydantic import BaseModel, Field
from shared.schema.tutor import ChatMessage, TutorChatInput, TutorChatOutput

from backend import security
from backend.depends import (
    AnalysisResultDBDep,
    RequestDBDep,
    TutorChatAgentDep,
    UserUUIDDep,
    ai_metered,
)
from backend.errors import TUTOR_FAILED
from backend.limits import TUTOR_MESSAGE_MAX_LENGTH
from backend.orm.models import AnalysisResults
from backend.schema.chat_message.public import ChatMessagePublic
from backend.services import tutor_chat
from backend.services.ai_usage import track_ai_request
from backend.services.tutor_chat import TutorChatError

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/results",
    tags=["results"],
)


class UserMessage(BaseModel):
    content: str = Field(max_length=TUTOR_MESSAGE_MAX_LENGTH)


class ResultRanking(BaseModel):
    """A single answer's live rank among submitted answers to the same problem."""

    problem_id: UUID
    rank: int = Field(ge=1)
    attempt_count: int = Field(ge=1)
    percentile: float = Field(ge=0, le=100)
    score: float = Field(ge=0, le=5)
    score_scale: int = 5


def get_valid_result(
    result_id: UUID, user_id: UserUUIDDep, result_db: AnalysisResultDBDep
) -> AnalysisResults:
    result = result_db.get(result_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Result not found"
        )
    if result.user_answer.analysis_session.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to chat with this result",
        )
    return result


ValidResultDep = Annotated[AnalysisResults, Depends(get_valid_result)]


def _average_score(result: AnalysisResults) -> float:
    if not result.criteria_scores:
        raise ValueError("채점 항목 점수가 없습니다.")
    return sum(item.score for item in result.criteria_scores) / len(
        result.criteria_scores
    )


@router.get("/{result_id}/ranking", response_model=ResultRanking)
def get_result_ranking(
    result: ValidResultDep,
    result_db: AnalysisResultDBDep,
) -> ResultRanking:
    """Calculate a live rank without persisting a stale aggregate."""
    problem_id = result.user_answer.analysis_session.problem_id
    attempts = [
        candidate
        for candidate in result_db.get_by_problem(problem_id)
        if candidate.criteria_scores
    ]
    if not attempts:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="비교할 채점 결과가 없습니다.",
        )

    current_score = _average_score(result)
    higher_score_count = sum(
        _average_score(candidate) > current_score for candidate in attempts
    )
    attempt_count = len(attempts)
    rank = higher_score_count + 1  # 동점자는 같은 등수(competition ranking)다.
    percentile = (
        100.0
        if attempt_count == 1
        else round((attempt_count - rank) / (attempt_count - 1) * 100, 1)
    )
    return ResultRanking(
        problem_id=problem_id,
        rank=rank,
        attempt_count=attempt_count,
        percentile=percentile,
        score=round(current_score, 2),
    )


@router.post("/{result_id}/chat", dependencies=[ai_metered("tutor_chat")])
async def chat_with_tutor(
    result_id: UUID,
    message: UserMessage,
    user_id: UserUUIDDep,
    chat_agent: TutorChatAgentDep,
    request_db: RequestDBDep,
) -> TutorChatOutput:
    request_db.close()  # LLM을 기다리는 동안 커넥션을 붙잡지 않는다
    try:
        chat = await asyncio.to_thread(tutor_chat.open_chat, user_id, result_id)
    except TutorChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc

    question = ChatMessage(role="user", content=message.content)
    res = await chat_agent.run(
        TutorChatInput(
            context_text=chat.context_text,
            history=[*tutor_chat.answered_turns(chat.messages), question],
            user_identifier=str(chat.user_id),
            session_id=str(chat.session_id),
        )
    )
    # 차단되거나 실패한 질문은 저장하지 않는다. 다음 질문 때 모델에 들어가면 안 된다.
    if res.error is None and res.reply.strip():
        await asyncio.to_thread(
            tutor_chat.save_message, chat.chat_id, "user", message.content
        )
        await asyncio.to_thread(
            tutor_chat.save_message, chat.chat_id, "assistant", res.reply
        )
    return res


@router.get("/{result_id}/chat", response_model=list[ChatMessagePublic])
async def retrive_chat(
    result_id: UUID,
    result: ValidResultDep,
):
    if not result.chat_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No chat session found"
        )

    history = result.chat_session.chat_messages
    return history


# WS /results/{result_id}/chat/ws — 스트리밍 + 가드레일이 적용된 Tutor Chat.
#
# 브라우저는 WebSocket 핸드셰이크에 커스텀 헤더(Authorization)를 실을 수 없으므로,
# HTTP 라우트가 쓰는 `AuthDep`(HTTPBearer, Request 기반)을 그대로 재사용할 수
# 없다. 대신 로그인 시 발급한 JWT를 쿼리 파라미터로 받아
# depends.get_current_user_id와 동일한 로직(서명·만료 검증 -> 사용자 조회)을 수행한다.
#
# 메시지 프로토콜 (JSON):
#   서버 -> 클라이언트: {"type": "ready", "history": [...]}                (연결 직후, 과거 대화 이력)
#   클라이언트 -> 서버:  평문 텍스트 (질문 메시지)
#   서버 -> 클라이언트: {"type": "chunk", "content": "..."}                (스트리밍 조각, 여러 번)
#   서버 -> 클라이언트: {"type": "done"}                                   (스트리밍 끝, 정상 완료)
#   서버 -> 클라이언트: {"type": "blocked", "reason": "..."}               (입력 가드레일 차단)
#   서버 -> 클라이언트: {"type": "error", "detail": "..."}                 (오류 시, 연결은 유지)
@router.websocket("/{result_id}/chat/ws")
async def chat_with_tutor_ws(
    websocket: WebSocket,
    result_id: UUID,
    token: str = Query(...),
) -> None:
    # DB 세션을 의존성으로 받지 않는다. 받으면 창이 열려 있는 내내 커넥션을 잡고 있다.
    await websocket.accept()

    try:
        chat = await asyncio.to_thread(
            tutor_chat.open_chat, security.decode_access_token(token), result_id
        )
    except TutorChatError as exc:
        await websocket.send_json({"type": "error", "detail": exc.detail})
        await websocket.close(code=4000 + exc.status)
        return

    # 대화가 진행되는 동안은 매 턴 DB를 다시 조회하지 않고, 이 메모리 상의 history에
    # 이어붙여 그래프 입력으로 재사용한다(WS 연결 시점에 검증한 result_id 기준 컨텍스트를
    # 그대로 유지 — 대화 중 다른 식별자가 언급되어도 영향받지 않는다). 답변까지 끝난
    # 턴만 넣으므로, 차단된 질문은 이후 턴에도 모델에 전달되지 않는다.
    history = tutor_chat.answered_turns(chat.messages)

    await websocket.send_json(
        {"type": "ready", "history": [m.model_dump() for m in chat.messages]}
    )

    try:
        while True:
            user_text = await websocket.receive_text()
            if not user_text.strip():
                continue
            if len(user_text) > TUTOR_MESSAGE_MAX_LENGTH:
                await websocket.send_json(
                    {
                        "type": "error",
                        "detail": f"질문은 {TUTOR_MESSAGE_MAX_LENGTH:,}자까지 보낼 수 있어요.",
                    }
                )
                continue
            question = ChatMessage(role="user", content=user_text)
            final_state: TutorChatState | None = None
            question_saved = False
            try:
                # 대화 한 턴이 AI 요청 1회로 미터링된다. 한도를 넘으면 진입 시
                # 429(HTTPException)가 나서 사용자 메시지도 저장하지 않는다.
                async with track_ai_request(chat.user_id, "tutor_chat"):
                    chat_input = TutorChatInput(
                        context_text=chat.context_text,
                        history=[*history, question],
                        user_identifier=str(chat.user_id),
                        session_id=str(chat.session_id),
                    )
                    # facade.stream_tutor_chat()이 그래프 실행을 Langfuse
                    # "tutor-chat-request" span으로 감싸므로 WS 라우트는 그래프 내부를
                    # 몰라도 된다. "chunk" = 텍스트 조각, "state" = 최종 state 스냅샷.
                    async for kind, payload in stream_tutor_chat(chat_input):
                        if kind == "chunk":
                            if not question_saved:
                                # 답변이 시작됐다 = 가드레일을 통과했다. 중간에 창을 닫아도
                                # 질문이 남도록 첫 조각 때 저장한다.
                                await asyncio.to_thread(
                                    tutor_chat.save_message,
                                    chat.chat_id,
                                    "user",
                                    user_text,
                                )
                                question_saved = True
                            await websocket.send_json(
                                {"type": "chunk", "content": payload}
                            )
                        elif kind == "state" and isinstance(payload, TutorChatState):
                            final_state = payload
            except WebSocketDisconnect:
                raise
            except HTTPException as exc:
                await websocket.send_json({"type": "error", "detail": exc.detail})
                continue
            except Exception:
                logger.exception("튜터 답변 실패")
                await websocket.send_json({"type": "error", "detail": TUTOR_FAILED})
                continue

            if final_state is None:
                await websocket.send_json({"type": "error", "detail": TUTOR_FAILED})
                continue

            if final_state.blocked:
                # 가드레일 차단 — chat_responder가 아예 실행되지 않아 chunk도, LLM 호출도 없었다.
                # 저장하지도, history에 넣지도 않는다.
                await websocket.send_json(
                    {"type": "blocked", "reason": final_state.block_reason}
                )
                continue

            if final_state.error:
                logger.error("튜터 답변 실패: %s", final_state.error)
                await websocket.send_json({"type": "error", "detail": TUTOR_FAILED})
                continue

            reply = final_state.reply
            if reply.strip():
                await asyncio.to_thread(
                    tutor_chat.save_message, chat.chat_id, "assistant", reply
                )
                history += [question, ChatMessage(role="assistant", content=reply)]

            await websocket.send_json({"type": "done"})
    except WebSocketDisconnect:
        pass
