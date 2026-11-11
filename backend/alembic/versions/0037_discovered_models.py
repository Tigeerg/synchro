"""Persist discovered provider models (BUG-008/BUG-009).

Adds provider_profiles.discovered_models (JSON, nullable). On discovery the
worker persists the full snapshot of DiscoveredModel items (categories, prices,
context lengths) so /image-models can offer a profile's own image models with
real per-image RUB prices instead of only the global settings.image_models.

Revision ID: 0037_discovered_models
Revises: 0036_research_mode
Create Date: 2026-11-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0037_discovered_models"
down_revision: str | None = "0036_research_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "provider_profiles",
        sa.Column("discovered_models", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("provider_profiles", "discovered_models")
