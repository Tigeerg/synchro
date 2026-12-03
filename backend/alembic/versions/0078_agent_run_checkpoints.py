"""Partial-answer checkpoints and single usage accrual per run (Stage 2.2).

Additive columns on ``agent_runs``: ``partial_text`` (checkpointed assistant text)
and ``usage_recorded`` (guards against double counting on a retried run).

Revision ID: 0078_agent_run_checkpoints
Revises: 0077_agent_message_queue
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0078_agent_run_checkpoints"
down_revision: str | None = "0077_agent_message_queue"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("partial_text", sa.Text(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column(
            "usage_recorded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "usage_recorded")
    op.drop_column("agent_runs", "partial_text")
