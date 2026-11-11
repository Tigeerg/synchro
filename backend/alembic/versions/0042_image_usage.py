"""Add image generation usage ledger for cost metering.

Each successful ``generate_image`` tool call records one row in ``image_usage``
per generated image, with the provider, model, image count and the per-image RUB
price. The ledger is cumulative and mirrors ``tts_usage``; it lets the owner see
how much of the budget image generation consumed per user. A price of 0 is still
recorded so the owner can see that images were generated even without a price
source.

Revision ID: 0042_image_usage
Revises: 0041_profile_category_defaults
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0042_image_usage"
down_revision: str | None = "0041_profile_category_defaults"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "image_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("images", sa.Integer(), nullable=False),
        sa.Column("cost_rub", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_image_usage_user_created", "image_usage", ["user_id", "created_at"])
    op.create_index("ix_image_usage_user_id", "image_usage", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_image_usage_user_id", table_name="image_usage")
    op.drop_index("ix_image_usage_user_created", table_name="image_usage")
    op.drop_table("image_usage")
