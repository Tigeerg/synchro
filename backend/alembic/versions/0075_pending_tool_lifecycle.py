"""Pending tool lifecycle: claim time, execution detail, stale recovery.

Revision ID: 0075_pending_tool_lifecycle
Revises: 0074_server_connections
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0075_pending_tool_lifecycle"
down_revision: str | None = "0074_server_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pending_tools",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("pending_tools", sa.Column("detail", sa.Text(), nullable=True))
    op.create_index(
        "ix_pending_tools_status_started_at",
        "pending_tools",
        ["status", "started_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_pending_tools_status_started_at", table_name="pending_tools")
    op.drop_column("pending_tools", "detail")
    op.drop_column("pending_tools", "started_at")
