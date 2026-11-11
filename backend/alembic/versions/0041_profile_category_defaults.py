"""Add per-category DEFAULT models to provider profiles (Step 2.6.12).

Extends provider_profiles with default_image_model / default_video_model /
default_audio_model (nullable String(120)). Each is a single model id chosen
from the corresponding category pool (image_models / video_models /
speech_models) and may be null when that category has no default. The columns
are added nullable so pre-migration rows read back as NULL.

Revision ID: 0041_profile_category_defaults
Revises: 0040_profile_category_models
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0041_profile_category_defaults"
down_revision: str | None = "0040_profile_category_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("default_image_model", "default_video_model", "default_audio_model"):
        op.add_column(
            "provider_profiles",
            sa.Column(column, sa.String(length=120), nullable=True),
        )


def downgrade() -> None:
    for column in ("default_image_model", "default_video_model", "default_audio_model"):
        op.drop_column("provider_profiles", column)
