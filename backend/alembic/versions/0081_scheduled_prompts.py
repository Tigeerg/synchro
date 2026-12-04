"""Scheduled prompts / automations (Stage 7).

Revision ID: 0081_scheduled_prompts
Revises: 0080_project_tool_permissions
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0081_scheduled_prompts"
down_revision: str | None = "0080_project_tool_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scheduled_prompts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("interval_seconds", sa.Integer(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_scheduled_prompts_user_id", "scheduled_prompts", ["user_id"])
    op.create_index(
        "ix_scheduled_prompts_conversation_id", "scheduled_prompts", ["conversation_id"]
    )
    op.create_index("ix_scheduled_prompts_due", "scheduled_prompts", ["enabled", "next_run_at"])
    op.create_index(
        "ix_scheduled_prompts_user_conversation",
        "scheduled_prompts",
        ["user_id", "conversation_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_scheduled_prompts_user_conversation", table_name="scheduled_prompts")
    op.drop_index("ix_scheduled_prompts_due", table_name="scheduled_prompts")
    op.drop_index("ix_scheduled_prompts_conversation_id", table_name="scheduled_prompts")
    op.drop_index("ix_scheduled_prompts_user_id", table_name="scheduled_prompts")
    op.drop_table("scheduled_prompts")
