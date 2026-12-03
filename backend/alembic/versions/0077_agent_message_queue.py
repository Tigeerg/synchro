"""Durable incoming message queue for browser-independent execution (Stage 2.1).

Additive: the interactive stream path is untouched; the queue is opt-in via
``SYNCHRO_AGENT_MESSAGE_QUEUE_ENABLED``.

Revision ID: 0077_agent_message_queue
Revises: 0076_agent_execution_journal
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0077_agent_message_queue"
down_revision: str | None = "0076_agent_execution_journal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_message_queue",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("attachment_ids", sa.JSON(), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_by", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["branch_id"], ["conversation_branches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_agent_queue_idempotency"),
    )
    op.create_index("ix_agent_message_queue_user_id", "agent_message_queue", ["user_id"])
    op.create_index(
        "ix_agent_message_queue_conversation_id", "agent_message_queue", ["conversation_id"]
    )
    op.create_index(
        "ix_agent_queue_conversation_status",
        "agent_message_queue",
        ["conversation_id", "status", "created_at"],
    )
    op.create_index(
        "ix_agent_queue_status_created", "agent_message_queue", ["status", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_agent_queue_status_created", table_name="agent_message_queue")
    op.drop_index("ix_agent_queue_conversation_status", table_name="agent_message_queue")
    op.drop_index("ix_agent_message_queue_conversation_id", table_name="agent_message_queue")
    op.drop_index("ix_agent_message_queue_user_id", table_name="agent_message_queue")
    op.drop_table("agent_message_queue")
