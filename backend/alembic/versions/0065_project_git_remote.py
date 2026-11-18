"""Optional GitHub storage for project git mirrors (step B).

Revision ID: 0065_project_git_remote
Revises: 0064_branch_run_status
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0065_project_git_remote"
down_revision: str | None = "0064_branch_run_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("git_remote_url", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("git_provider", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("git_token_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("git_token_encrypted")
        batch.drop_column("git_provider")
        batch.drop_column("git_remote_url")
