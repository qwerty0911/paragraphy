"""LangGraph state for the weekly skill report agent."""

from pydantic import BaseModel
from shared.schema.skill_report import (
    WeeklySkillReportOutput,
    WeeklySkillReportRequest,
)


class SkillReportState(BaseModel):
    request: WeeklySkillReportRequest
    report: WeeklySkillReportOutput | None = None
    error: str | None = None
    # error가 생성 실패가 아니라 입력 가드레일 차단인지
    blocked: bool = False
