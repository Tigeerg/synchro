"""Allow the same file to be attached to a chat more than once.

Re-sending the same document in a later message is a real use case; the old
unique (conversation_id, file_id) constraint blocked it. Free (unbound) duplicates
are still collapsed in application code, so the composer does not show twins.

Revision ID: 0030_attachment_duplicates
Revises: 0029_user_usage_totals
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0030_attachment_duplicates"
down_revision: str | None = "0029_user_usage_totals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "uq_conversation_attachments_conversation_file"


def upgrade() -> None:
    with op.batch_alter_table("conversation_attachments") as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="unique")


def downgrade() -> None:
    with op.batch_alter_table("conversation_attachments") as batch_op:
        batch_op.create_unique_constraint(_CONSTRAINT, ["conversation_id", "file_id"])
