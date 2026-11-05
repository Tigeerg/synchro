"""Backfill owner and repair summaries produced by the pre-fix cutoff logic.

Revision ID: 0003_owner_backfill
Revises: 0002_security_memory
Create Date: 2026-11-05

The data repair is intentionally one-way: downgrade cannot reconstruct which messages
were hidden by the old summary cutoff.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_owner_backfill"
down_revision: str | None = "0002_security_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing installations predate the owner flag: the oldest account becomes owner.
    op.execute(
        "UPDATE users SET is_owner = true "
        "WHERE is_owner = false "
        "AND NOT EXISTS (SELECT 1 FROM users AS existing WHERE existing.is_owner = true) "
        "AND id = (SELECT id FROM users ORDER BY created_at ASC, id ASC LIMIT 1)"
    )
    # Old cutoff logic could hide messages that were never actually summarized.
    op.execute(
        "UPDATE conversations SET summary_through_sequence = 0 WHERE summary_through_sequence > 0"
    )
    op.execute(
        "UPDATE conversations SET summary = NULL WHERE summary IS NOT NULL AND trim(summary) = ''"
    )


def downgrade() -> None:
    # One-way data repair: the original broken cutoff cannot be reconstructed safely.
    pass
