"""Add provider_billing snapshots (task-aitunnel-billing).

A per-fetch snapshot of actual provider spend pulled from AITunnel's own billing
API (GET /v1/aitunnel/usage). Scoped by user_id (owner). Stored alongside our
estimated ledger (Message.cost_rub / image_usage / tts_usage) so the owner can
compare actual vs estimated and reconcile drift.

Revision ID: 0049_provider_billing
Revises: 0048_platform_provider_cats
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0049_provider_billing"
down_revision: str | None = "0048_platform_provider_cats"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_billing",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider_profile_id", sa.Uuid(), nullable=True),
        sa.Column("period_preset", sa.String(length=32), nullable=True),
        sa.Column("group_by", sa.String(length=64), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("from_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("to_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("cost_rub", sa.Numeric(16, 6), nullable=False),
        sa.Column("tool_cost_rub", sa.Numeric(16, 6), nullable=False),
        sa.Column("log_cost_rub", sa.Numeric(16, 6), nullable=False),
        sa.Column("cache_savings_rub", sa.Numeric(16, 6), nullable=False),
        sa.Column("discount_savings_rub", sa.Numeric(16, 6), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("cached_tokens", sa.Integer(), nullable=False),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["provider_profile_id"], ["provider_profiles.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_provider_billing_user_id", "provider_billing", ["user_id"])
    op.create_index(
        "ix_provider_billing_user_created", "provider_billing", ["user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_provider_billing_user_created", table_name="provider_billing")
    op.drop_index("ix_provider_billing_user_id", table_name="provider_billing")
    op.drop_table("provider_billing")
