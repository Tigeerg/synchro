"""Standalone thematic chats: preset key on conversations.

Revision ID: 0009_conversation_presets
Revises: 0008_flow
Create Date: 2026-11-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_conversation_presets"
down_revision: str | None = "0008_flow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(sa.Column("preset_key", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_conversations_preset_key", ["preset_key"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_index("ix_conversations_preset_key")
        batch_op.drop_column("preset_key")
