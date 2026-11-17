"""Add a persistent plan (Focus Chain) to conversations.

The agent keeps a short list of steps with statuses (pending/in_progress/done)
on the chat itself, so it survives context compaction and is visible in the UI.

Revision ID: 0062_conversation_plan
Revises: 0061_bug_reports
Create Date: 2026-11-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0062_conversation_plan"
down_revision: str | None = "0061_bug_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("plan", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("plan")
