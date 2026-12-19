"""Conversation-scoped tool permissions (Stage 13a, C2).

Adds ``conversation_tool_permissions`` for allow/ask/deny rules that work in
ordinary chats ("theme"), the hidden personal assistant chat and project chats
when no project rule applies. ``expires_at`` is reserved for temporary rules.

Revision ID: 0090_conversation_tool_permissions
Revises: 0089_conversation_critic_mode
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0090_conversation_tool_permissions"
down_revision: str | None = "0089_conversation_critic_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation_tool_permissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("skill_key", sa.String(length=64), nullable=False),
        sa.Column("resource_pattern", sa.String(length=200), nullable=False),
        sa.Column("decision", sa.String(length=8), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id",
            "skill_key",
            "resource_pattern",
            name="uq_conversation_permission",
        ),
    )
    op.create_index(
        "ix_conversation_permission_lookup",
        "conversation_tool_permissions",
        ["conversation_id", "skill_key", "revoked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversation_permission_lookup", table_name="conversation_tool_permissions")
    op.drop_table("conversation_tool_permissions")
