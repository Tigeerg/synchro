"""Document fragments table for RAG (step 5.1, 1.86.0)."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0085_doc_chunks"
down_revision: str | None = "0084_workspace_team_priority"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "doc_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_no", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["workspace_files.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_doc_chunks_user_id", "doc_chunks", ["user_id"])
    op.create_index("ix_doc_chunks_file_id", "doc_chunks", ["file_id"])
    op.create_index("ux_doc_chunks_file_chunk", "doc_chunks", ["file_id", "chunk_no"], unique=True)


def downgrade() -> None:
    op.drop_index("ux_doc_chunks_file_chunk", table_name="doc_chunks")
    op.drop_index("ix_doc_chunks_file_id", table_name="doc_chunks")
    op.drop_index("ix_doc_chunks_user_id", table_name="doc_chunks")
    op.drop_table("doc_chunks")
