from uuid import UUID

from pydantic import BaseModel, Field
from shared.schema.rubric import Rubric as RubricBase
from shared.schema.rubric import RubricGenerationRequest

from backend.limits import (
    MODEL_ANSWER_MAX_LENGTH,
    PROBLEM_CONTENT_MAX_LENGTH,
    RUBRIC_DESCRIPTION_MAX_LENGTH,
)


class RubricCreate(RubricBase):
    problem_id: UUID


class RubricUpdate(BaseModel):
    criteria: str | None = None
    description: str | None = None


class RubricDraft(RubricBase): ...


class RubricInput(BaseModel):
    """사용자가 직접 보내는 채점 기준."""

    criteria: str = Field(max_length=256)
    description: str | None = Field(
        default=None, max_length=RUBRIC_DESCRIPTION_MAX_LENGTH
    )


class RubricGenerationInput(RubricGenerationRequest):
    content: str = Field(max_length=PROBLEM_CONTENT_MAX_LENGTH)
    model_answer: str | None = Field(default=None, max_length=MODEL_ANSWER_MAX_LENGTH)
