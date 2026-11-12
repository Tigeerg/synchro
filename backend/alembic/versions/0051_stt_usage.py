"""Add speech recognition usage ledger for cost metering.

Each real (non-local) server speech recognition call records one row in
``stt_usage`` with the provider, whole seconds of audio and the RUB price,
mirroring ``tts_usage`` and ``image_usage``. It is cumulative and never
decremented, so it feeds both the per-user usage summary and the admin
analytics. A price of 0 (no price configured) is still recorded so the owner
can see audio was recognized.

Revision ID: 0051_stt_usage
Revises: 0050_invite_code_encrypted
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0051_stt_usage"
down_revision: str | None = "0050_invite_code_encrypted"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stt_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("seconds", sa.Integer(), nullable=False),
        sa.Column("cost_rub", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stt_usage_user_created", "stt_usage", ["user_id", "created_at"])
    op.create_index("ix_stt_usage_user_id", "stt_usage", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_stt_usage_user_id", table_name="stt_usage")
    op.drop_index("ix_stt_usage_user_created", table_name="stt_usage")
    op.drop_table("stt_usage")
