"""Add themed task lists and list membership columns to tasks (Step 4.5 hub).

A ``task_lists`` row is a themed checklist (Google Keep style). Each entry is a
``tasks`` row with ``list_id`` set and ``kind`` = ``item`` (checkbox) or
``heading`` (a plain divider line such as "Понедельник"). ``position`` orders
entries inside a list.

Revision ID: 0058_task_lists
Revises: 0057_assistant_tasks
Create Date: 2026-11-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0058_task_lists"
down_revision: str | None = "0057_assistant_tasks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_lists",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_task_lists_user_id", "task_lists", ["user_id"])
    op.create_index("ix_task_lists_user_position", "task_lists", ["user_id", "position"])

    with op.batch_alter_table("tasks") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(length=16), nullable=False, server_default="item")
        )
        batch.add_column(sa.Column("list_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column("position", sa.Integer(), nullable=False, server_default="0")
        )
        batch.create_foreign_key(
            "fk_tasks_list_id", "task_lists", ["list_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_index("ix_tasks_list_id", ["list_id"])


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.drop_index("ix_tasks_list_id")
        batch.drop_constraint("fk_tasks_list_id", type_="foreignkey")
        batch.drop_column("position")
        batch.drop_column("list_id")
        batch.drop_column("kind")
    op.drop_index("ix_task_lists_user_position", table_name="task_lists")
    op.drop_index("ix_task_lists_user_id", table_name="task_lists")
    op.drop_table("task_lists")
