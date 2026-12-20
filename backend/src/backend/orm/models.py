from datetime import datetime
from enum import StrEnum
from typing import Any, Optional, override
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter
from shared.schema.analysis import AnalysisResult as AnalysisResultBase
from shared.schema.analysis import CriteriaScore
from shared.schema.grammar import GrammarResult
from shared.schema.problem import ProblemContent
from shared.schema.rubric import Rubric as RubricBase
from shared.schema.skill_report import SkillAssessment
from shared.schema.tutor import ChatMessage as ChatMessageBase
from sqlalchemy import Index, UniqueConstraint
from sqlmodel import (
    JSON,
    Column,
    Field,
    Relationship,
    SQLModel,
    TypeDecorator,
)


class PydanticJSON[T](TypeDecorator[T]):
    impl = JSON
    cache_ok = True

    def __init__(self, target_type: type[T]):
        super().__init__()
        self.adapter = TypeAdapter(target_type)

    @override
    def process_bind_param(self, value: Any, dialect: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        return self.adapter.dump_python(value, mode="json")

    @override
    def process_result_value(self, value: Any, dialect: Any) -> T | None:
        if value is None:
            return None
        return self.adapter.validate_python(value)


class TimeStampMixin(SQLModel):
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=ZoneInfo("Asia/Seoul"))
    )


"""
USERS {
    uuid id PK
    text user_name
    string email "nullable"
    datetime created_at
}
"""


class UserBase(SQLModel):
    user_name: str
    email: str | None = Field(default=None, max_length=320)


class Users(UserBase, TimeStampMixin, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    # 예전 아이디/비밀번호 가입 방식의 argon2 해시. 지금은 Google/게스트 로그인만 쓰므로
    # 읽지 않지만, 기존 DB와의 호환을 위해 컬럼은 남겨 둔다.
    password_hash: str | None = Field(default=None, max_length=255)
    is_guest: bool = Field(default=False)

    analysis_sessions: list["AnalysisSessions"] = Relationship(back_populates="user")
    problems: list["Problems"] = Relationship(back_populates="user")
    skill_reports: list["UserSkillReports"] = Relationship(back_populates="user")
    coach_messages: list["CoachMessages"] = Relationship(back_populates="user")
    oauth_accounts: list["OAuthAccounts"] = Relationship(back_populates="user")


"""
OAUTH_ACCOUNTS {
    uuid id PK
    uuid user_id FK
    string provider "google | github"
    string provider_user_id "제공자가 주는 고유 ID(sub / id)"
    string email "nullable, 가입 당시 제공자 이메일"
    datetime created_at
}
"""


class OAuthAccounts(TimeStampMixin, table=True):
    """소셜 로그인 계정과 서비스 사용자(Users)의 연결.

    이메일이 아니라 제공자의 고유 ID로 사용자를 찾는다. 이메일은 바뀌거나
    재사용될 수 있어서, 이메일로 기존 계정에 자동 연결하면 계정 탈취 위험이 있다.
    """

    __tablename__ = "oauth_accounts"  # type: ignore
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_user_id", name="uq_oauth_accounts_provider_uid"
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    provider: str = Field(max_length=20)
    provider_user_id: str = Field(max_length=255)
    email: str | None = Field(default=None, max_length=320)

    user: Users = Relationship(back_populates="oauth_accounts")


"""
USER_SKILL_REPORTS {
    uuid id PK
    uuid user_id FK
    string period_type
    datetime period_start
    datetime period_end
    int review_count
    json skill_scores
    text overall_skill_comment
    text next_learning_goal
    json recommended_actions
    datetime created_at
}
"""


class UserSkillReportBase(SQLModel):
    period_type: str = Field(default="weekly", max_length=16)
    period_start: datetime
    period_end: datetime
    review_count: int = Field(ge=1)
    overall_skill_comment: str
    next_learning_goal: str
    recommended_actions: list[str] = Field(sa_column=Column(PydanticJSON(list[str])))


class UserSkillReports(UserSkillReportBase, TimeStampMixin, table=True):
    __tablename__ = "user_skill_reports"  # type: ignore
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "period_type",
            "period_start",
            "period_end",
            name="uq_user_skill_reports_period",
        ),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id")
    skill_scores: list[SkillAssessment] = Field(
        sa_column=Column(PydanticJSON(list[SkillAssessment]))
    )

    user: Users = Relationship(back_populates="skill_reports")
    coach_messages: list["CoachMessages"] = Relationship(back_populates="skill_report")


"""
COACH_MESSAGES {
    uuid id PK
    uuid user_id FK
    uuid skill_report_id FK
    string recipient_email
    string message_type
    string title
    text content
    string status
    datetime scheduled_at
    datetime sent_at
    datetime created_at
}
"""


class CoachMessageStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class CoachMessageBase(SQLModel):
    recipient_email: str = Field(max_length=320)
    message_type: str = Field(default="weekly_report", max_length=32)
    title: str = Field(max_length=200)
    content: str
    status: CoachMessageStatus = Field(default=CoachMessageStatus.PENDING)
    scheduled_at: datetime | None = None
    sent_at: datetime | None = None


class CoachMessages(CoachMessageBase, TimeStampMixin, table=True):
    __tablename__ = "coach_messages"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id")
    skill_report_id: UUID = Field(foreign_key="user_skill_reports.id")

    user: Users = Relationship(back_populates="coach_messages")
    skill_report: UserSkillReports = Relationship(back_populates="coach_messages")


"""
PROBLEMS {
    uuid id PK
    string title
    bool created_by_user
    uuid user_id FK "nullable"
    string university "nullable"
    int year "nullable"
    text content
    text model_answer "nullable"
}
"""


class ProblemBase(ProblemContent):
    created_by_user: bool
    university: str | None = Field(None, max_length=32)
    year: int | None = None


class Problems(ProblemBase, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID | None = Field(None, foreign_key="users.id")
    source_report_id: UUID | None = Field(None, foreign_key="user_skill_reports.id")

    user: Users | None = Relationship(back_populates="problems")
    rubrics: list["Rubrics"] = Relationship(back_populates="problem")
    analysis_sessions: list["AnalysisSessions"] = Relationship(back_populates="problem")


"""
RUBRICS {
    uuid id PK
    uuid problem_id FK
    string criteria
    text description "nullable"
}
"""


class Rubrics(RubricBase, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    problem_id: UUID = Field(foreign_key="problems.id")

    problem: Problems = Relationship(back_populates="rubrics")


"""
ANALYSIS_SESSIONS {
    uuid id PK
    uuid user_id FK
    uuid problem_id FK
    UNIQUE (user_id, problem_id)
    datetime created_at
}
"""


class AnalysisSessionBase(SQLModel):
    pass


class AnalysisSessions(AnalysisSessionBase, TimeStampMixin, table=True):
    __tablename__ = "analysis_sessions"  # type: ignore
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "problem_id",
            name="uq_analysis_sessions_user_problem",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id")
    problem_id: UUID = Field(foreign_key="problems.id")

    user: Users = Relationship(back_populates="analysis_sessions")
    user_answers: list["UserAnswers"] = Relationship(
        back_populates="analysis_session",
        sa_relationship_kwargs={"order_by": "UserAnswers.created_at"},
    )
    problem: Problems = Relationship(back_populates="analysis_sessions")


"""
USER_ANSWERS {
    uuid id PK
    uuid session_id FK
    text user_answer
    string status
    string name
    datetime created_at
}
"""


class Status(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"


class UserAnswerBase(SQLModel):
    user_answer: str
    status: Status
    name: str = Field(max_length=50)


class UserAnswers(UserAnswerBase, TimeStampMixin, table=True):
    __tablename__ = "user_answers"  # type: ignore

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    session_id: UUID = Field(foreign_key="analysis_sessions.id")

    analysis_session: AnalysisSessions = Relationship(back_populates="user_answers")
    analysis_result: Optional["AnalysisResults"] = Relationship(
        back_populates="user_answer"
    )


"""
ANALYSIS_RESULTS {
    uuid id PK
    uuid answer_id FK

    json grammar_result
    json criteria_scores
    text overall_comment

    UNIQUE (answer_id)
    datetime created_at
}
"""


class AnalysisResults(AnalysisResultBase, TimeStampMixin, table=True):
    __tablename__ = "analysis_results"  # type: ignore
    # 답안 하나에 결과 하나. 같은 답안을 동시에 채점해도 행이 둘 생기지 않는다.
    __table_args__ = (UniqueConstraint("answer_id", name="uq_analysis_results_answer"),)
    grammar_result: GrammarResult = Field(sa_column=Column(PydanticJSON(GrammarResult)))
    criteria_scores: list[CriteriaScore] = Field(
        sa_column=Column(PydanticJSON(list[CriteriaScore]))
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    answer_id: UUID = Field(foreign_key="user_answers.id")

    user_answer: UserAnswers = Relationship(back_populates="analysis_result")
    chat_session: Optional["ChatSessions"] = Relationship(
        back_populates="analysis_result"
    )


"""
CHAT_SESSIONS {
    uuid id PK
    uuid result_id FK
    UNIQUE (result_id)
    datetime created_at
}
"""


class ChatSessionBase(SQLModel):
    pass


class ChatSessions(ChatSessionBase, TimeStampMixin, table=True):
    __tablename__ = "chat_sessions"  # type: ignore
    __table_args__ = (UniqueConstraint("result_id", name="uq_chat_sessions_result"),)
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    result_id: UUID = Field(foreign_key="analysis_results.id")

    analysis_result: AnalysisResults = Relationship(back_populates="chat_session")
    # 순서를 지정하지 않으면 Postgres는 저장한 순서대로 돌려준다는 보장이 없다.
    chat_messages: list["ChatMessages"] = Relationship(
        back_populates="chat_session",
        sa_relationship_kwargs={"order_by": "ChatMessages.created_at"},
    )


"""
CHAT_MESSAGES {
    uuid id PK
    uuid chat_id FK
    string role
    text content
    datetime created_at
}
"""


class ChatMessages(ChatMessageBase, TimeStampMixin, table=True):
    __tablename__ = "chat_messages"  # type: ignore
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    chat_id: UUID = Field(foreign_key="chat_sessions.id")

    chat_session: ChatSessions = Relationship(back_populates="chat_messages")


"""
AI_REQUESTS {
    uuid id PK
    uuid user_id FK
    string feature "grading | tutor_chat | rubric | recommend | ..."
    string status "running | ok | error"
    int latency_ms "요청 전체(엔드투엔드)"
    int llm_call_count
    int input_tokens
    int cached_input_tokens
    int output_tokens
    int reasoning_tokens
    float cost_usd "nullable, 단가를 모르는 모델이면 비움"
    string error "nullable"
    datetime created_at
}
LLM_CALLS {
    uuid id PK
    uuid request_id FK
    string model
    int input_tokens
    int cached_input_tokens
    int output_tokens
    int reasoning_tokens
    int latency_ms
    int ttft_ms "nullable, 첫 토큰까지"
    float cost_usd "nullable"
    bool ok
    string error "nullable"
    datetime created_at
}
"""


class AIRequests(TimeStampMixin, table=True):
    """사용자가 AI 기능을 한 번 쓴 기록(미터링·일일 한도의 단위).

    채점 한 번에도 가드레일·채점 복제본 등 LLM 호출이 여러 번 일어나므로,
    호출 단위(LLMCalls)와 요청 단위를 나눠 기록한다. 토큰·비용은 조회를 빠르게
    하려고 요청 행에도 합계를 적어 둔다.
    """

    __tablename__ = "ai_requests"  # type: ignore
    __table_args__ = (
        Index("ix_ai_requests_user_created", "user_id", "created_at"),
        Index("ix_ai_requests_created", "created_at"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id")
    feature: str = Field(max_length=32, index=True)
    status: str = Field(default="running", max_length=16)
    latency_ms: int | None = None
    llm_call_count: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float | None = None
    error: str | None = Field(default=None, max_length=500)

    llm_calls: list["LLMCalls"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class LLMCalls(TimeStampMixin, table=True):
    """LLM API 호출 1회의 토큰·지연시간·비용."""

    __tablename__ = "llm_calls"  # type: ignore

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    request_id: UUID = Field(foreign_key="ai_requests.id", index=True)
    model: str = Field(max_length=100)
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: int = 0
    ttft_ms: int | None = None
    cost_usd: float | None = None
    ok: bool = True
    error: str | None = Field(default=None, max_length=500)

    request: AIRequests = Relationship(back_populates="llm_calls")


"""
AI_QUOTA_REJECTIONS {
    uuid id PK
    uuid user_id FK
    string feature
    string limit_kind "requests | tokens"
    datetime created_at
}
"""


class AIQuotaRejections(TimeStampMixin, table=True):
    """일일 한도에 막혀 429를 받은 기록. 관리자 화면에서 한도가 적절한지 본다.

    막힌 요청은 LLM을 부르지 않았으므로 ``ai_requests``에는 남지 않는다(한도에도 안 잡힌다).
    """

    __tablename__ = "ai_quota_rejections"  # type: ignore
    __table_args__ = (Index("ix_ai_quota_rejections_created", "created_at"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    feature: str = Field(max_length=32)
    limit_kind: str = Field(max_length=16)
