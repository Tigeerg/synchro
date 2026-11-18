"""Full-text search for messages on PostgreSQL (tsvector + GIN).

SQLite (dev/tests) keeps the ILIKE fallback; the generated column and index are
created only on PostgreSQL.

Revision ID: 0066_messages_fts
Revises: 0065_project_git_remote
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0066_messages_fts"
down_revision: str | None = "0065_project_git_remote"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(
        "ALTER TABLE messages ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', coalesce(content, ''))) STORED"
    )
    op.execute("CREATE INDEX ix_messages_content_tsv ON messages USING GIN (content_tsv)")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_messages_content_tsv")
    op.execute("ALTER TABLE messages DROP COLUMN IF EXISTS content_tsv")
