"""Add per-category model ids to provider profiles (Step 2.6.12).

Adds provider_profiles.image_models / video_models / speech_models (JSON).
Each holds the model ids selected for that task category in the provider
dialog. Columns are added nullable with a ``'[]'`` server default so pre-
migration rows read back as an empty list; new rows default to ``[]`` via
the ORM.

Revision ID: 0040_profile_category_models
Revises: 0039_model_preferences
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0040_profile_category_models"
down_revision: str | None = "0039_model_preferences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("image_models", "video_models", "speech_models"):
        op.add_column(
            "provider_profiles",
            sa.Column(
                column,
                sa.JSON(),
                nullable=True,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade() -> None:
    for column in ("image_models", "video_models", "speech_models"):
        op.drop_column("provider_profiles", column)
