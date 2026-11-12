"""Add platform access columns to users (Step 2.10.2).

``users`` gains ``platform_provider_id`` (the platform provider key assigned to
this user for managed/trial accounts) and ``trial_until`` (the end of the trial
window). Together with ``tier`` (added in 0044) they complete the admin
"access" model: tier, assigned key and trial end. Quotas already live on the
user (0022) and are managed separately via ``/admin/users/{id}/quotas``.

Revision ID: 0046_user_platform_access
Revises: 0045_platform_providers
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0046_user_platform_access"
down_revision: str | None = "0045_platform_providers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("platform_provider_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_users_platform_provider_id",
            "platform_providers",
            ["platform_provider_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_users_platform_provider_id", ["platform_provider_id"])
        batch_op.add_column(sa.Column("trial_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("trial_until")
        batch_op.drop_index("ix_users_platform_provider_id")
        batch_op.drop_constraint("fk_users_platform_provider_id", type_="foreignkey")
        batch_op.drop_column("platform_provider_id")
