"""Add a timestamped ledger for auxiliary LLM calls (BUG-025 p1).

Chat-title generation and file-summary (conspect) calls are real provider spend
but are not tied to a chat message, so they were missing from the monthly quota
basis. ``llm_aux_usage`` records each call with a ``created_at`` so
``quotas.month_usage`` can include it.

Revision ID: 0069_llm_aux_usage
Revises: 0068_drop_lowcard_indexes
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0069_llm_aux_usage"
down_revision: str | None = "0068_drop_lowcard_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_aux_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_rub", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_llm_aux_usage_user_created", "llm_aux_usage", ["user_id", "created_at"])
    op.create_index("ix_llm_aux_usage_user_id", "llm_aux_usage", ["user_id"])
    op.create_index("ix_llm_aux_usage_conversation_id", "llm_aux_usage", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_aux_usage_conversation_id", table_name="llm_aux_usage")
    op.drop_index("ix_llm_aux_usage_user_id", table_name="llm_aux_usage")
    op.drop_index("ix_llm_aux_usage_user_created", table_name="llm_aux_usage")
    op.drop_table("llm_aux_usage")
