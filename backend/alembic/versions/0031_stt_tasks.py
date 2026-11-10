"""Add stt_tasks table for asynchronous long-recording speech recognition.

Step 3.1: long audio is uploaded, stored as a pending task, recognized in the
background in ~30 s/~1 MB chunks and polled for status. The row keeps only
metadata plus a JSON result; the temp audio file path is nulled on cleanup.

Revision ID: 0031_stt_tasks
Revises: 0030_attachment_duplicates
Create Date: 2026-11-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0031_stt_tasks"
down_revision: str | None = "0030_attachment_duplicates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stt_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("audio_path", sa.String(length=500), nullable=True),
        sa.Column("fragment_count", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stt_tasks_user_created", "stt_tasks", ["user_id", "created_at"])
    op.create_index("ix_stt_tasks_user_id", "stt_tasks", ["user_id"])
    op.create_index("ix_stt_tasks_status", "stt_tasks", ["status"])


def downgrade() -> None:
    op.drop_index("ix_stt_tasks_status", table_name="stt_tasks")
    op.drop_index("ix_stt_tasks_user_id", table_name="stt_tasks")
    op.drop_index("ix_stt_tasks_user_created", table_name="stt_tasks")
    op.drop_table("stt_tasks")
