"""Add per-conversation image usage.

The ``image_usage`` ledger records one row per generated image. Linking each
row to the conversation that generated it lets us show image spend per chat
(``conversation_usage``) in addition to the existing per-user totals. The new
column is nullable and ON DELETE SET NULL so deleting a conversation keeps the
row in the cumulative user-level ledger without a dangling reference.

Revision ID: 0043_image_usage_conversation
Revises: 0042_image_usage
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0043_image_usage_conversation"
down_revision: str | None = "0042_image_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("image_usage") as batch_op:
        batch_op.add_column(sa.Column("conversation_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_image_usage_conversation_id",
            "conversations",
            ["conversation_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_image_usage_conversation_id", ["conversation_id"])


def downgrade() -> None:
    with op.batch_alter_table("image_usage") as batch_op:
        batch_op.drop_index("ix_image_usage_conversation_id")
        batch_op.drop_column("conversation_id")
