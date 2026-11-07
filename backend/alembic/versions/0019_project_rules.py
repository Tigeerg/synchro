"""Project instructions (rules) field.

Revision ID: 0019_project_rules
Revises: 0018_projects_system
Create Date: 2026-11-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019_project_rules"
down_revision: str | None = "0018_projects_system"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Free-form project rules (Step 2.7.2). Nullable so existing rows need no
    # backfill; it is owned by the project (and through it by the user), so no
    # extra index is required for row-level scoping.
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("instructions", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("instructions")
