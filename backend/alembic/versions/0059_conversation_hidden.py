"""Add a hidden flag to conversations for system chats (embedded assistant chat).

The embedded assistant chat lives only inside the Assistant section; it must not
appear in the hub conversation list. ``hidden`` keeps such chats out of the list
while remaining reachable by id.

Revision ID: 0059_conversation_hidden
Revises: 0058_task_lists
Create Date: 2026-11-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0059_conversation_hidden"
down_revision: str | None = "0058_task_lists"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(
            sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.text("false"))
        )
        batch.create_index("ix_conversations_hidden", ["hidden"])


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.drop_index("ix_conversations_hidden")
        batch.drop_column("hidden")
