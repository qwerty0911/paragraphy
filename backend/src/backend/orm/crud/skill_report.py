from datetime import datetime
from uuid import UUID

from sqlmodel import col, select

from backend.orm.crud._base import CRUDBase
from backend.orm.models import UserSkillReports
from backend.schema.skill_report import UserSkillReportCreate


class CRUDUserSkillReport(
    CRUDBase[UserSkillReports, UserSkillReportCreate, UserSkillReportCreate]
):
    def get_by_user(self, user_id: UUID) -> list[UserSkillReports]:
        statement = (
            select(self.model)
            .where(col(self.model.user_id) == user_id)
            .order_by(col(self.model.period_end).desc())
        )
        return list(self.session.exec(statement).all())

    def get_by_user_and_period(
        self,
        user_id: UUID,
        period_type: str,
        period_start: datetime,
        period_end: datetime,
    ) -> UserSkillReports | None:
        statement = (
            select(self.model)
            .where(col(self.model.user_id) == user_id)
            .where(col(self.model.period_type) == period_type)
            .where(col(self.model.period_start) == period_start)
            .where(col(self.model.period_end) == period_end)
        )
        return self.session.exec(statement).first()
