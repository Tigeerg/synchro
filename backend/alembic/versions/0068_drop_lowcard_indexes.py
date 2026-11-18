"""Drop low-cardinality single-column indexes.

``conversations.hidden`` has two values and ``bug_reports.status`` a handful; the
planner gains nothing from a dedicated index while every row change pays for it.
The composite ``ix_bug_reports_status_created`` still serves status filters.

Revision ID: 0068_drop_lowcard_indexes
Revises: 0067_tasks_notes_keep
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0068_drop_lowcard_indexes"
down_revision: str | None = "0067_tasks_notes_keep"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_conversations_hidden")
    op.execute("DROP INDEX IF EXISTS ix_bug_reports_status")


def downgrade() -> None:
    op.create_index("ix_conversations_hidden", "conversations", ["hidden"])
    op.create_index("ix_bug_reports_status", "bug_reports", ["status"])
