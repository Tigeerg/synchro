"""Persist tool steps as message parts (summary, detail, assistant message link).

Revision ID: 0091_tool_run_message_parts
Revises: 0090_conversation_tool_permissions
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0091_tool_run_message_parts"
down_revision: str | None = "0090_conversation_tool_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tool_runs") as batch:
        batch.add_column(sa.Column("message_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("summary", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("detail", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_tool_runs_message_id_messages",
            "messages",
            ["message_id"],
            ["id"],
            ondelete="CASCADE",
        )
    op.create_index(
        "ix_tool_runs_message_created",
        "tool_runs",
        ["message_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_tool_runs_message_created", table_name="tool_runs")
    with op.batch_alter_table("tool_runs") as batch:
        batch.drop_constraint("fk_tool_runs_message_id_messages", type_="foreignkey")
        batch.drop_column("detail")
        batch.drop_column("summary")
        batch.drop_column("message_id")
