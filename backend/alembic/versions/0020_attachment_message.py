"""Bind conversation attachments to the sent message.

Revision ID: 0020_attachment_message
Revises: 0019_project_rules
Create Date: 2026-11-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020_attachment_message"
down_revision: str | None = "0019_project_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Step 2.7.2 (0.35.0): a conversation attachment is tied to the user message
    # it was sent with. Nullable so existing rows need no backfill; on messages
    # deletion the binding is removed (the attachment row itself survives). SQLite
    # cannot add a foreign key in place, so the change runs through batch mode.
    with op.batch_alter_table("conversation_attachments") as batch_op:
        batch_op.add_column(sa.Column("message_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_conversation_attachments_message_id",
            "messages",
            ["message_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_conversation_attachments_message_id", ["message_id"])


def downgrade() -> None:
    with op.batch_alter_table("conversation_attachments") as batch_op:
        batch_op.drop_index("ix_conversation_attachments_message_id")
        batch_op.drop_constraint("fk_conversation_attachments_message_id", type_="foreignkey")
        batch_op.drop_column("message_id")
