"""Add per-chat Plan/Act flag (stage 9).

Adds ``conversations.plan_mode`` (bool, default false). When enabled the
assistant may only read materials and update the plan until the user approves
it; mutating tools are blocked server-side.

Revision ID: 0088_conversation_plan_mode
Revises: 0087_workspace_file_versions
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0088_conversation_plan_mode"
down_revision: str | None = "0087_workspace_file_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "plan_mode",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("conversations", "plan_mode")
