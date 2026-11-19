"""Manual display order for workspace files (drag-and-drop reordering).

Revision ID: 0071_workspace_sort_order
Revises: 0070_pending_tools
Create Date: 2026-11-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0071_workspace_sort_order"
down_revision: str | None = "0070_pending_tools"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspace_files",
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_workspace_files_project_sort", "workspace_files", ["project_id", "sort_order"]
    )


def downgrade() -> None:
    op.drop_index("ix_workspace_files_project_sort", table_name="workspace_files")
    op.drop_column("workspace_files", "sort_order")
