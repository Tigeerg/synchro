"""Add per-provider RUB/USD rate for OpenRouter price conversion (idea 7.18).

Revision ID: 0073_provider_rub_rate
Revises: 0072_provider_profile_proxy
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0073_provider_rub_rate"
down_revision = "0072_provider_profile_proxy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "provider_profiles",
        sa.Column("rub_per_usd", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("provider_profiles", "rub_per_usd")
