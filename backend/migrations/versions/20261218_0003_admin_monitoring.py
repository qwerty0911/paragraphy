"""admin monitoring

관리자 모니터링: 일일 한도 초과(429) 기록 테이블, 전체 사용자 대상 기간 집계용 인덱스.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18 19:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "ai_quota_rejections",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "feature", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False
        ),
        sa.Column(
            "limit_kind", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("ai_quota_rejections", schema=None) as batch_op:
        batch_op.create_index(
            "ix_ai_quota_rejections_created", ["created_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_ai_quota_rejections_user_id"), ["user_id"], unique=False
        )

    # 관리자 화면은 사용자 구분 없이 기간으로 모은다(기존 인덱스는 user_id가 앞).
    with op.batch_alter_table("ai_requests", schema=None) as batch_op:
        batch_op.create_index("ix_ai_requests_created", ["created_at"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("ai_requests", schema=None) as batch_op:
        batch_op.drop_index("ix_ai_requests_created")

    with op.batch_alter_table("ai_quota_rejections", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_ai_quota_rejections_user_id"))
        batch_op.drop_index("ix_ai_quota_rejections_created")

    op.drop_table("ai_quota_rejections")
