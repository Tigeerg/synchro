"""Add provider profile per-model context-window overrides (Step 2.6.8 §6.3).

Stores exact-model context-window sizes (tokens) that override the global
``model_context_windows`` defaults for a provider profile. The column is
nullable so pre-existing rows read back cleanly; new profiles default to an
empty map via the ORM and discovery can persist advertised lengths here.

Revision ID: 0034_provider_profile_context_windows
Revises: 0033_user_presets
Create Date: 2026-11-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034_provider_profile_context_windows"
down_revision: str | None = "0033_user_presets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "provider_profiles",
        sa.Column("model_context_windows", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("provider_profiles", "model_context_windows")
