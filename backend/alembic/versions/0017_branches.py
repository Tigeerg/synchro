"""Conversation branches and message branch_id.

Revision ID: 0017_branches
Revises: 0016_attachments_project_mode
Create Date: 2026-11-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_branches"
down_revision: str | None = "0016_attachments_project_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Branch table is created first so messages.branch_id can reference it. The
    # main thread and every branch keep their own sequence space; the former
    # global UNIQUE(conversation_id, sequence) would reject a branch message
    # that reuses sequence 1, so it is replaced by two partial unique indexes
    # scoped by branch_id (NULL -> main thread).
    op.create_table(
        "conversation_branches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("parent_message_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), server_default="Ветка", nullable=False),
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
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_message_id"], ["messages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conversation_branches_conversation",
        "conversation_branches",
        ["conversation_id"],
        unique=False,
    )

    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_constraint("uq_messages_conversation_sequence", type_="unique")
        batch_op.add_column(sa.Column("branch_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_messages_branch_id",
            "conversation_branches",
            ["branch_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_messages_branch_id", ["branch_id"])
        batch_op.create_index(
            "uq_messages_conversation_sequence_main",
            ["conversation_id", "sequence"],
            unique=True,
            sqlite_where=sa.text("branch_id IS NULL"),
            postgresql_where=sa.text("branch_id IS NULL"),
        )
        batch_op.create_index(
            "uq_messages_conversation_branch_sequence",
            ["conversation_id", "branch_id", "sequence"],
            unique=True,
            sqlite_where=sa.text("branch_id IS NOT NULL"),
            postgresql_where=sa.text("branch_id IS NOT NULL"),
        )


def downgrade() -> None:
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index("uq_messages_conversation_branch_sequence")
        batch_op.drop_index("uq_messages_conversation_sequence_main")
        batch_op.drop_index("ix_messages_branch_id")
        batch_op.drop_constraint("fk_messages_branch_id", type_="foreignkey")
        batch_op.drop_column("branch_id")
        batch_op.create_unique_constraint(
            "uq_messages_conversation_sequence", ["conversation_id", "sequence"]
        )

    op.drop_index("ix_conversation_branches_conversation", table_name="conversation_branches")
    op.drop_table("conversation_branches")
