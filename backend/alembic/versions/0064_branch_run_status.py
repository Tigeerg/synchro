"""Branch execution state for parallel / mid-turn branches (3.3 B2).

Revision ID: 0064_branch_run_status
Revises: 0063_file_versions
Create Date: 2026-11-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0064_branch_run_status"
down_revision: str | None = "0063_file_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversation_branches") as batch:
        batch.add_column(
            sa.Column("run_status", sa.String(length=16), server_default="idle", nullable=False)
        )
        batch.add_column(sa.Column("run_intent", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversation_branches") as batch:
        batch.drop_column("finished_at")
        batch.drop_column("started_at")
        batch.drop_column("run_intent")
        batch.drop_column("run_status")
