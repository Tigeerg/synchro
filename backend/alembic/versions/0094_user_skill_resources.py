"""Progressive-disclosure resources for user skills (references/scripts/assets).

Revision ID: 0094_user_skill_resources
Revises: 0093_agent_tunings
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0094_user_skill_resources"
down_revision: str | None = "0093_agent_tunings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user_skills") as batch:
        batch.add_column(sa.Column("resources", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user_skills") as batch:
        batch.drop_column("resources")
