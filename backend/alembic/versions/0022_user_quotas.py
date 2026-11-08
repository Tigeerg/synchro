"""Add monthly quota limits to users.

Revision ID: 0022_user_quotas
Revises: 0021_agent_tasks
Create Date: 2026-11-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022_user_quotas"
down_revision: str | None = "0021_agent_tasks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Step 2.10: per-user monthly limits over model spend. NULL means no
    # limit; enforcement is by calendar month (UTC) against messages.
    op.add_column("users", sa.Column("monthly_token_limit", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("monthly_cost_limit", sa.Numeric(12, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "monthly_cost_limit")
    op.drop_column("users", "monthly_token_limit")
