"""Add per-file summary fields for large-file "session" processing (3.1).

Each file is summarised once (sequentially) from its anonymised extracted text;
chat context uses the summary instead of injecting whole documents, so token
limits are not consumed all at once.

Revision ID: 0027_file_summary
Revises: 0026_device_capabilities
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0027_file_summary"
down_revision: str | None = "0026_device_capabilities"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspace_files", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column(
        "workspace_files",
        sa.Column("summary_status", sa.String(length=16), nullable=False, server_default="none"),
    )
    op.add_column(
        "workspace_files",
        sa.Column("summary_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workspace_files", "summary_updated_at")
    op.drop_column("workspace_files", "summary_status")
    op.drop_column("workspace_files", "summary")
