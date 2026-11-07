"""Project color.

Revision ID: 0015_project_color
Revises: 0014_project_agent_models
Create Date: 2026-11-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015_project_color"
down_revision: str | None = "0014_project_agent_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("color", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "color")
