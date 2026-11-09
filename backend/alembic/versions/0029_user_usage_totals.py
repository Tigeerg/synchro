"""Add cumulative usage counters to users (deletion-safe overall statistics).

Totals are incremented on every paid model call and never decremented when a
chat is deleted, so the overall spend/token statistics do not shrink. Existing
history is backfilled from live messages and conversation summaries.

Revision ID: 0029_user_usage_totals
Revises: 0028_conversation_style_prompt
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0029_user_usage_totals"
down_revision: str | None = "0028_conversation_style_prompt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("total_input_tokens", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "users",
        sa.Column("total_output_tokens", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "users",
        sa.Column(
            "total_cost_rub",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
            server_default="0",
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE users SET
              total_input_tokens =
                COALESCE((SELECT SUM(m.input_tokens) FROM messages m
                          JOIN conversations c ON c.id = m.conversation_id
                          WHERE c.user_id = users.id), 0)
                + COALESCE((SELECT SUM(c.summary_input_tokens) FROM conversations c
                            WHERE c.user_id = users.id), 0),
              total_output_tokens =
                COALESCE((SELECT SUM(m.output_tokens) FROM messages m
                          JOIN conversations c ON c.id = m.conversation_id
                          WHERE c.user_id = users.id), 0)
                + COALESCE((SELECT SUM(c.summary_output_tokens) FROM conversations c
                            WHERE c.user_id = users.id), 0),
              total_cost_rub =
                COALESCE((SELECT SUM(m.cost_rub) FROM messages m
                          JOIN conversations c ON c.id = m.conversation_id
                          WHERE c.user_id = users.id), 0)
                + COALESCE((SELECT SUM(c.summary_cost_rub) FROM conversations c
                            WHERE c.user_id = users.id), 0)
            """
        )
    )


def downgrade() -> None:
    op.drop_column("users", "total_cost_rub")
    op.drop_column("users", "total_output_tokens")
    op.drop_column("users", "total_input_tokens")
