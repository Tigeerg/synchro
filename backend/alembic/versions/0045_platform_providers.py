"""Add platform provider keys (Step 2.10.2).

The ``platform_providers`` table holds the platform's own API provider keys
used to serve managed/trial users within their quotas. The plaintext key is
never stored or returned: ``api_key_encrypted`` holds Fernet ciphertext and
``api_key_hint`` the last four characters. The table is platform-wide (no user
reference yet; a per-user link comes in A2.3).

Revision ID: 0045_platform_providers
Revises: 0044_invites
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0045_platform_providers"
down_revision: str | None = "0044_invites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "platform_providers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=True),
        sa.Column("api_key_encrypted", sa.Text(), nullable=True),
        sa.Column("api_key_hint", sa.String(length=8), nullable=True),
        sa.Column("models", sa.JSON(), nullable=False),
        sa.Column(
            "default_model",
            sa.String(length=120),
            nullable=False,
            server_default="",
        ),
        sa.Column("prices", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_platform_providers_created_at", "platform_providers", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_platform_providers_created_at", table_name="platform_providers")
    op.drop_table("platform_providers")
