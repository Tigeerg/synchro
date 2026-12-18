"""Document chunk embeddings for RAG (step 5.4b, 1.90.0)."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0086_doc_chunk_embeddings"
down_revision: str | None = "0085_doc_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("doc_chunks", sa.Column("embedding", sa.JSON(), nullable=True))
    op.add_column(
        "doc_chunks",
        sa.Column("embedding_model", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "doc_chunks",
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("doc_chunks", "embedded_at")
    op.drop_column("doc_chunks", "embedding_model")
    op.drop_column("doc_chunks", "embedding")
