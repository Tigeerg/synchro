"""Add TTS usage ledger for speech synthesis cost metering.

A real (non-cached) Yandex SpeechKit synthesis is billed per character in Yandex
Cloud. This table tracks each such call per user so the owner can see spend; Piper
is local/free and is not recorded.

Revision ID: 0025_tts_usage
Revises: 0024_project_preset_optional
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025_tts_usage"
down_revision: str | None = "0024_project_preset_optional"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tts_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("voice", sa.String(length=120), nullable=False),
        sa.Column("characters", sa.Integer(), nullable=False),
        sa.Column("cost_rub", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tts_usage_user_created", "tts_usage", ["user_id", "created_at"])
    op.create_index("ix_tts_usage_user_id", "tts_usage", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_tts_usage_user_id", table_name="tts_usage")
    op.drop_index("ix_tts_usage_user_created", table_name="tts_usage")
    op.drop_table("tts_usage")
