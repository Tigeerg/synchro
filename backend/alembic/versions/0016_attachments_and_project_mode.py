"""Conversation attachments and project mode.

Revision ID: 0016_attachments_and_project_mode
Revises: 0015_project_color
Create Date: 2026-11-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_attachments_and_project_mode"
down_revision: str | None = "0015_project_color"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("mode", sa.String(length=16), server_default="files", nullable=False),
    )
    op.create_table(
        "conversation_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(now())"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["workspace_files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id", "file_id", name="uq_conversation_attachments_conversation_file"
        ),
    )
    op.create_index(
        "ix_conversation_attachments_conversation_id",
        "conversation_attachments",
        ["conversation_id"],
        unique=False,
    )
    op.create_index(
        "ix_conversation_attachments_file_id",
        "conversation_attachments",
        ["file_id"],
        unique=False,
    )
    op.create_index(
        "ix_conversation_attachments_user_id",
        "conversation_attachments",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_conversation_attachments_user_id", table_name="conversation_attachments")
    op.drop_index("ix_conversation_attachments_file_id", table_name="conversation_attachments")
    op.drop_index(
        "ix_conversation_attachments_conversation_id", table_name="conversation_attachments"
    )
    op.drop_table("conversation_attachments")
    op.drop_column("projects", "mode")
