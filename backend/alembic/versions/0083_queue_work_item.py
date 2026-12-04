"""Queue supports project work-item runs (A3).

Revision ID: 0083_queue_work_item
Revises: 0082_project_workspace
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0083_queue_work_item"
down_revision: str | None = "0082_project_workspace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # batch_alter_table handles SQLite's missing ALTER-constraint support.
    with op.batch_alter_table("agent_message_queue") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(length=16), server_default="chat", nullable=False)
        )
        batch.add_column(sa.Column("work_item_id", sa.Uuid(), nullable=True))
        batch.create_index("ix_agent_message_queue_work_item_id", ["work_item_id"])
        batch.create_foreign_key(
            "fk_agent_queue_work_item",
            "project_work_items",
            ["work_item_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("agent_message_queue") as batch:
        batch.drop_constraint("fk_agent_queue_work_item", type_="foreignkey")
        batch.drop_index("ix_agent_message_queue_work_item_id")
        batch.drop_column("work_item_id")
        batch.drop_column("kind")
