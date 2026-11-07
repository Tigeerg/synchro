"""Workspace file text extraction.

Revision ID: 0013_workspace_extract
Revises: 0012_user_oauth_accounts
Create Date: 2026-11-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013_workspace_extract"
down_revision: str | None = "0012_user_oauth_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspace_files",
        sa.Column("extract_status", sa.String(length=16), nullable=False, server_default="pending"),
    )
    op.add_column("workspace_files", sa.Column("extract_error", sa.Text(), nullable=True))
    op.add_column("workspace_files", sa.Column("extracted_text", sa.Text(), nullable=True))
    op.add_column("workspace_files", sa.Column("extract_meta", sa.JSON(), nullable=True))
    op.add_column(
        "workspace_files", sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("workspace_files", "extracted_at")
    op.drop_column("workspace_files", "extract_meta")
    op.drop_column("workspace_files", "extracted_text")
    op.drop_column("workspace_files", "extract_error")
    op.drop_column("workspace_files", "extract_status")
