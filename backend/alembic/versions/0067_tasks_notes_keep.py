"""Tasks and notes upgrades for Step 4.5.2 (labels/subtasks/reminders, Keep notes).

Revision ID: 0067_tasks_notes_keep
Revises: 0066_messages_fts
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0067_tasks_notes_keep"
down_revision: str | None = "0066_messages_fts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("labels", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("parent_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("reminder_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_tasks_parent_id", "tasks", ["parent_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_tasks_parent_id", ["parent_id"])

    with op.batch_alter_table("notes") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(length=16), server_default="text", nullable=False)
        )
        batch.add_column(sa.Column("color", sa.String(length=16), nullable=True))
        batch.add_column(
            sa.Column("pinned", sa.Boolean(), server_default="false", nullable=False)
        )
        batch.add_column(
            sa.Column("archived", sa.Boolean(), server_default="false", nullable=False)
        )
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("checklist", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("reminder_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("notes") as batch:
        batch.drop_column("reminder_at")
        batch.drop_column("checklist")
        batch.drop_column("deleted_at")
        batch.drop_column("archived")
        batch.drop_column("pinned")
        batch.drop_column("color")
        batch.drop_column("kind")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_index("ix_tasks_parent_id")
        batch.drop_constraint("fk_tasks_parent_id", type_="foreignkey")
        batch.drop_column("reminder_at")
        batch.drop_column("parent_id")
        batch.drop_column("labels")
