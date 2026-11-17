"""Add workspace file version history (checkpoints / rollback).

Keeps a snapshot of a generated file before it is replaced by a regeneration,
so the earlier version can be restored.

Revision ID: 0063_file_versions
Revises: 0062_conversation_plan
Create Date: 2026-11-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0063_file_versions"
down_revision: str | None = "0062_conversation_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_file_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("mime", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.String(length=32), server_default="regenerated", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_file_versions_conversation",
        "workspace_file_versions",
        ["conversation_id", "created_at"],
    )
    op.create_index("ix_file_versions_project", "workspace_file_versions", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_file_versions_project", table_name="workspace_file_versions")
    op.drop_index("ix_file_versions_conversation", table_name="workspace_file_versions")
    op.drop_table("workspace_file_versions")
