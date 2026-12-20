"""unique results

답안 하나에 채점 결과 하나, 결과 하나에 튜터 대화 하나만 있게 유니크 제약을 건다.
동시에 채점해 생긴 중복 행이 있으면 먼저 합친다. 튜터 메시지는 지우지 않고 옮긴다.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-19 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

results = sa.table(
    "analysis_results",
    sa.column("id", sa.Uuid()),
    sa.column("answer_id", sa.Uuid()),
    sa.column("created_at", sa.DateTime()),
)
chats = sa.table(
    "chat_sessions",
    sa.column("id", sa.Uuid()),
    sa.column("result_id", sa.Uuid()),
    sa.column("created_at", sa.DateTime()),
)
messages = sa.table("chat_messages", sa.column("chat_id", sa.Uuid()))


def _merge_duplicates(
    table: sa.TableClause, owner: str, child: sa.TableClause, child_key: str
) -> None:
    """``owner``가 같은 행 중 가장 최근 것만 남기고, 딸린 행은 남은 쪽으로 옮긴다."""
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(table.c.id, table.c[owner]).order_by(
            table.c.created_at.desc(), table.c.id
        )
    ).all()
    kept: dict[object, object] = {}
    for row_id, owner_id in rows:
        if owner_id not in kept:
            kept[owner_id] = row_id
            continue
        connection.execute(
            sa.update(child)
            .where(child.c[child_key] == row_id)
            .values({child_key: kept[owner_id]})
        )
        connection.execute(sa.delete(table).where(table.c.id == row_id))


def upgrade() -> None:
    """Upgrade schema."""
    _merge_duplicates(results, "answer_id", chats, "result_id")
    _merge_duplicates(chats, "result_id", messages, "chat_id")

    with op.batch_alter_table("analysis_results", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_analysis_results_answer", ["answer_id"])
    with op.batch_alter_table("chat_sessions", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_chat_sessions_result", ["result_id"])


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("chat_sessions", schema=None) as batch_op:
        batch_op.drop_constraint("uq_chat_sessions_result", type_="unique")
    with op.batch_alter_table("analysis_results", schema=None) as batch_op:
        batch_op.drop_constraint("uq_analysis_results_answer", type_="unique")
