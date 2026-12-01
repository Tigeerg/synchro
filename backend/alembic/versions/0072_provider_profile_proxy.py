"""Add per-provider proxy egress (idea 7.19).

Revision ID: 0072_provider_profile_proxy
Revises: 0071_workspace_sort_order
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0072_provider_profile_proxy"
down_revision = "0071_workspace_sort_order"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "provider_profiles",
        sa.Column("proxy_url_encrypted", sa.Text(), nullable=True),
    )
    op.add_column(
        "provider_profiles",
        sa.Column("proxy_url_hint", sa.String(length=8), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("provider_profiles", "proxy_url_hint")
    op.drop_column("provider_profiles", "proxy_url_encrypted")
