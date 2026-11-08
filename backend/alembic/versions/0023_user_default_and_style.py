"""Add user default provider profile and conversation answer style.

Revision ID: 0023_user_default_and_style
Revises: 0022_user_quotas
Create Date: 2026-11-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023_user_default_and_style"
down_revision: str | None = "0022_user_quotas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A chat without an explicit profile and without a project falls back to
    # the user's default provider profile (Step 2.10 multi-provider UX).
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("default_provider_profile_id", sa.Uuid(), nullable=True))
        batch_op.create_index(
            "ix_users_default_provider_profile_id", ["default_provider_profile_id"]
        )
        batch_op.create_foreign_key(
            "fk_users_default_provider_profile_id",
            "provider_profiles",
            ["default_provider_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Per-chat answer style for Flow: brief / normal / detailed (NULL = normal).
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(sa.Column("style", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_column("style")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("fk_users_default_provider_profile_id", type_="foreignkey")
        batch_op.drop_index("ix_users_default_provider_profile_id")
        batch_op.drop_column("default_provider_profile_id")
