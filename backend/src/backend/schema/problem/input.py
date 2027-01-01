from uuid import UUID

from pydantic import BaseModel, Field
from shared.schema.recommend import RecommendRequest

from backend.limits import (
    KEYWORD_MAX_LENGTH,
    MODEL_ANSWER_MAX_LENGTH,
    PROBLEM_CONTENT_MAX_LENGTH,
    RUBRIC_MAX_COUNT,
)
from backend.orm.models import ProblemBase
from backend.schema.rubric.input import RubricInput


class ProblemCreate(ProblemBase):
    user_id: UUID | None = None
    source_report_id: UUID | None = None


class ProblemUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    model_answer: str | None = None


class Criteria(BaseModel):
    created_by_user: bool | None = None
    university: str | None = None
    year: int | None = None


class CustomProblemCreate(BaseModel):
    title: str = Field(max_length=256)
    content: str = Field(max_length=PROBLEM_CONTENT_MAX_LENGTH)
    model_answer: str | None = Field(default=None, max_length=MODEL_ANSWER_MAX_LENGTH)
    rubrics: list[RubricInput] = Field(min_length=1, max_length=RUBRIC_MAX_COUNT)


class RecommendInput(RecommendRequest):
    keyword: str = Field(max_length=KEYWORD_MAX_LENGTH)
