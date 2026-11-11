"""Add per-account default image model.

Adds users.default_image_model (String(120), nullable). A chat created without
an explicit per-chat image model snapshots this value so new chats use the
account-wide default; NULL keeps the platform default (settings.default_image_model).

Revision ID: 0038_user_default_image_model
Revises: 0037_discovered_models
Create Date: 2026-11-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0038_user_default_image_model"
down_revision: str | None = "0037_discovered_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("default_image_model", sa.String(length=120), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "default_image_model")
