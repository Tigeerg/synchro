"""Add per-chat image-generation model (Idea 1.3).

Stores the image model chosen for a chat (conversations.image_model). NULL
means the chat inherits the platform default image model. The value is
validated against settings.image_models at the API boundary.

Revision ID: 0035_image_model
Revises: 0034_ctx_windows
Create Date: 2026-11-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0035_image_model"
down_revision: str | None = "0034_ctx_windows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("image_model", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "image_model")
