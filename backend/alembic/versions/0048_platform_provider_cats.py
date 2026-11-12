"""Add per-category models and defaults to platform providers (Step 2.6.12).

Mirrors ProviderProfile: adds platform_providers.image_models /
video_models / speech_models (JSON) and default_image_model /
default_video_model / default_audio_model (nullable String(120)). The JSON
columns are added nullable with a ``'[]'`` server default so pre-migration
rows read back as an empty list; new rows default to ``[]`` via the ORM. The
default columns are nullable so pre-migration rows read back as NULL.

Revision ID: 0048_platform_provider_cats
Revises: 0047_user_preset_access
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0048_platform_provider_cats"
down_revision: str | None = "0047_user_preset_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("image_models", "video_models", "speech_models"):
        op.add_column(
            "platform_providers",
            sa.Column(
                column,
                sa.JSON(),
                nullable=True,
                server_default=sa.text("'[]'"),
            ),
        )
    for column in ("default_image_model", "default_video_model", "default_audio_model"):
        op.add_column(
            "platform_providers",
            sa.Column(column, sa.String(length=120), nullable=True),
        )


def downgrade() -> None:
    for column in (
        "default_image_model",
        "default_video_model",
        "default_audio_model",
        "image_models",
        "video_models",
        "speech_models",
    ):
        op.drop_column("platform_providers", column)
