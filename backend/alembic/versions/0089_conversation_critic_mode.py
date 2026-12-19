"""Add per-chat answer critic flag (stage 10b).

Adds ``conversations.critic_mode`` (bool, default false). When enabled a
second-pass critic checks the finished answer and may replace it with a revised
version.

Revision ID: 0089_conversation_critic_mode
Revises: 0088_conversation_plan_mode
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0089_conversation_critic_mode"
down_revision: str | None = "0088_conversation_plan_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "critic_mode",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("conversations", "critic_mode")
