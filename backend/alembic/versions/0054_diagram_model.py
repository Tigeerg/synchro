"""Store a canonical block-diagram model on diagram attachments (D2/D3).

``create_diagram`` / ``create_drawio`` persisted only the rendered bytes, so
there was no editable single source of truth to serve via the diagram endpoints
or to round-trip edits back through. This migration adds a nullable JSON column
``diagram_model`` on ``workspace_files`` holding the canonical
``{title, direction, nodes[], edges[]}`` model (the same pattern as the existing
``extract_meta`` JSON column). No backfill is needed: the model is written when
a diagram is generated.

Revision ID: 0054_diagram_model
Revises: 0053_anonymized_text
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0054_diagram_model"
down_revision: str | None = "0053_anonymized_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspace_files", sa.Column("diagram_model", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("workspace_files", "diagram_model")
