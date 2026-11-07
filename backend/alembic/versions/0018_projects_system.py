"""Hidden system projects (is_system flag).

Revision ID: 0018_projects_system
Revises: 0017_branches
Create Date: 2026-11-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_projects_system"
down_revision: str | None = "0017_branches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # System projects (e.g. "Вложения" for chats without a project) are created
    # internally and excluded from user-facing project lists. Existing rows are
    # regular user projects, so the default is false.
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(
            sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false"))
        )


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("is_system")
