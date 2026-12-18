from typing import Annotated
from uuid import UUID

from agent import (
    AnalysisAgent,
    RecommendAgent,
    RubricAgent,
    SkillReportAgent,
    TutorChatAgent,
)
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from shared.protocol import (
    AnalysisAgentProtocol,
    RecommendAgentProtocol,
    RubricAgentProtocol,
    SkillReportAgentProtocol,
    TutorChatAgentProtocol,
)

from backend import security
from backend.orm.crud import (
    CRUDAnalysisResult,
    CRUDAnalysisSession,
    CRUDChatMessage,
    CRUDChatSession,
    CRUDCoachMessage,
    CRUDProblem,
    CRUDRubric,
    CRUDUser,
    CRUDUserAnswer,
    CRUDUserSkillReport,
)
from backend.services import ai_usage

bearer_scheme = HTTPBearer(auto_error=False)


def get_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    """`Authorization: Bearer <JWT>` 헤더의 토큰. 없으면 401."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 필요합니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


AuthDep = Annotated[str, Depends(get_bearer_token)]
UserDBDep = Annotated[CRUDUser, Depends()]
ProblemDBDep = Annotated[CRUDProblem, Depends()]
AnalysisSessionDBDep = Annotated[CRUDAnalysisSession, Depends()]
RubricDBDep = Annotated[CRUDRubric, Depends()]
UserAnswerDBDep = Annotated[CRUDUserAnswer, Depends()]
UserSkillReportDBDep = Annotated[CRUDUserSkillReport, Depends()]
AnalysisResultDBDep = Annotated[CRUDAnalysisResult, Depends()]
ChatSessionDBDep = Annotated[CRUDChatSession, Depends()]
ChatMessageDBDep = Annotated[CRUDChatMessage, Depends()]
CoachMessageDBDep = Annotated[CRUDCoachMessage, Depends()]


def get_current_user_id(user_db: UserDBDep, token: AuthDep) -> UUID:
    user_id = security.decode_access_token(token)
    user = user_db.get(user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 만료되었거나 올바르지 않은 토큰입니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user.id


UserUUIDDep = Annotated[UUID, Depends(get_current_user_id)]


def ai_metered(feature: str):
    """AI 기능 엔드포인트용 의존성: 일일 한도 확인 + 사용량 기록.

    ``dependencies=[ai_metered("grading")]``처럼 쓴다. 엔드포인트가 끝나면
    (성공이든 실패든) 그 안의 LLM 호출 토큰·비용·지연시간이 DB에 남는다.
    """

    async def _dependency(user_id: UserUUIDDep):
        async with ai_usage.track_ai_request(user_id, feature) as request:
            yield request

    return Depends(_dependency)


def require_member(user_db: UserDBDep, user_id: UserUUIDDep) -> None:
    user = user_db.get(user_id)
    if user is not None and user.is_guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="게스트 계정은 사용할 수 없는 기능이에요. Google로 로그인한 뒤 이용해 주세요.",
        )


MemberOnlyDep = Depends(require_member)


def get_rubric_agent() -> RubricAgentProtocol:
    return RubricAgent()


def get_analysis_agent() -> AnalysisAgentProtocol:
    return AnalysisAgent()


def get_tutor_chat_agent() -> TutorChatAgentProtocol:
    return TutorChatAgent()


def get_recommend_agent() -> RecommendAgentProtocol:
    return RecommendAgent()


def get_skill_report_agent() -> SkillReportAgentProtocol:
    return SkillReportAgent()


RubricAgentDep = Annotated[RubricAgentProtocol, Depends(get_rubric_agent)]

AnalysisAgentDep = Annotated[AnalysisAgentProtocol, Depends(get_analysis_agent)]

TutorChatAgentDep = Annotated[TutorChatAgentProtocol, Depends(get_tutor_chat_agent)]

RecommendAgentDep = Annotated[RecommendAgentProtocol, Depends(get_recommend_agent)]

SkillReportAgentDep = Annotated[
    SkillReportAgentProtocol, Depends(get_skill_report_agent)
]
