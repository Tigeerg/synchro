"""Add account-level per-category model preferences (Step 2.6.11).

Adds users.model_preferences (JSON). New chats read the text/images defaults
from it, and the chat-settings pickers filter by the per-category ``available``
lists, so a user can pin their preferred models per task. The column is added
nullable with a ``'{}'`` server default so pre-existing rows read back as an
empty map; new rows default to ``{}`` via the ORM.

Revision ID: 0039_model_preferences
Revises: 0038_user_default_image_model
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0039_model_preferences"
down_revision: str | None = "0038_user_default_image_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "model_preferences",
            sa.JSON(),
            nullable=True,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "model_preferences")
