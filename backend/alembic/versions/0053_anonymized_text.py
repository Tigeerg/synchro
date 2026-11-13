"""Precompute anonymised text for workspace files (Viewer-load P0.1).

``/text`` and the chat attachment context used to call ``anonymize`` on every
request, which is CPU work that blocks the single uvicorn event loop. This
migration adds two columns that store the anonymised text and the redaction
count once, computed during extraction, so reads no longer re-run the
anonymizer. Existing already-extracted files are backfilled here.

The policy that produced the text is stored in ``extract_meta['policy']``;
today it is always the default ``pii`` policy.

Revision ID: 0053_anonymized_text
Revises: 0052_server_settings_audit
Create Date: 2026-11-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0053_anonymized_text"
down_revision: str | None = "0052_server_settings_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspace_files", sa.Column("anonymized_text", sa.Text(), nullable=True))
    op.add_column(
        "workspace_files",
        sa.Column(
            "anonymized_redactions",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )

    # Backfill already-extracted files so their previews keep working without a
    # re-extraction. Anonymisation is pure Python, safe to run here.
    from app.services.anonymize import DEFAULT_POLICY, anonymize

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, extracted_text FROM workspace_files "
            "WHERE extract_status = 'ready' AND extracted_text IS NOT NULL"
        )
    ).fetchall()
    for row_id, text in rows:
        anonymized, redactions = anonymize(text, DEFAULT_POLICY)
        conn.execute(
            sa.text(
                "UPDATE workspace_files "
                "SET anonymized_text = :anonymized, anonymized_redactions = :redactions "
                "WHERE id = :row_id"
            ),
            {"anonymized": anonymized, "redactions": redactions, "row_id": row_id},
        )


def downgrade() -> None:
    op.drop_column("workspace_files", "anonymized_redactions")
    op.drop_column("workspace_files", "anonymized_text")
