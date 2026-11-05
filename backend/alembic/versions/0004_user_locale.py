"""Add the user interface locale.

Revision ID: 0004_user_locale
Revises: 0003_owner_backfill
Create Date: 2026-11-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_user_locale"
down_revision: str | None = "0003_owner_backfill"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("locale", sa.String(length=5), nullable=False, server_default="ru"),
    )


def downgrade() -> None:
    op.drop_column("users", "locale")
