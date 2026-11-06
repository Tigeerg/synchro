"""Flow mode: conversation mode, one Flow per user and flow notes.

Revision ID: 0008_flow
Revises: 0007_provider_profiles
Create Date: 2026-11-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_flow"
down_revision: str | None = "0007_provider_profiles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(
            sa.Column(
                "mode",
                sa.String(length=16),
                nullable=False,
                server_default="standard",
            )
        )

    op.create_index(
        "ix_conversations_mode",
        "conversations",
        ["mode"],
        unique=False,
    )
    # SQLite and PostgreSQL both support partial unique indexes. They keep
    # exactly one Flow chat per user without limiting standard chats.
    op.create_index(
        "uq_conversations_user_flow",
        "conversations",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("mode = 'flow'"),
        postgresql_where=sa.text("mode = 'flow'"),
    )

    op.create_table(
        "flow_notes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_flow_notes_user_id",
        "flow_notes",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_flow_notes_conversation_id",
        "flow_notes",
        ["conversation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_flow_notes_conversation_id", table_name="flow_notes")
    op.drop_index("ix_flow_notes_user_id", table_name="flow_notes")
    op.drop_table("flow_notes")

    op.drop_index("uq_conversations_user_flow", table_name="conversations")
    op.drop_index("ix_conversations_mode", table_name="conversations")

    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_column("mode")
