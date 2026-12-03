"""Project-scoped tool permissions (Stage 4).

Revision ID: 0080_project_tool_permissions
Revises: 0079_agent_events
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0080_project_tool_permissions"
down_revision: str | None = "0079_agent_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_tool_permissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("skill_key", sa.String(length=64), nullable=False),
        sa.Column("resource_pattern", sa.String(length=200), nullable=False),
        sa.Column("decision", sa.String(length=8), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "skill_key", "resource_pattern", name="uq_project_permission"
        ),
    )
    op.create_index(
        "ix_project_tool_permissions_project_id", "project_tool_permissions", ["project_id"]
    )
    op.create_index("ix_project_tool_permissions_user_id", "project_tool_permissions", ["user_id"])
    op.create_index(
        "ix_project_permission_lookup",
        "project_tool_permissions",
        ["project_id", "skill_key", "revoked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_project_permission_lookup", table_name="project_tool_permissions")
    op.drop_index("ix_project_tool_permissions_user_id", table_name="project_tool_permissions")
    op.drop_index("ix_project_tool_permissions_project_id", table_name="project_tool_permissions")
    op.drop_table("project_tool_permissions")
