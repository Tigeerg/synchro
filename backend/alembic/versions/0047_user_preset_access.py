"""Add user_preset_access allow-list table (Step 2.10.2, A4).

A per-user allow-list of catalog preset keys the account may use. Semantics are
allow-list based: no rows = unrestricted (all presets), any rows = only the
listed presets. ``granted_by`` records the admin who granted each entry and is
nullable so it survives the granting user's removal.

Revision ID: 0047_user_preset_access
Revises: 0046_user_platform_access
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0047_user_preset_access"
down_revision: str | None = "0046_user_platform_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_preset_access",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("preset_key", sa.String(length=64), nullable=False),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["granted_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "preset_key", name="uq_user_preset_access_user_key"),
    )
    op.create_index("ix_user_preset_access_user_id", "user_preset_access", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_preset_access_user_id", table_name="user_preset_access")
    op.drop_table("user_preset_access")
