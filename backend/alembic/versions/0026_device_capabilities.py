"""Add declared capabilities to device keys (Step 3.1, Э5).

A device announces the capabilities it can execute during the agent WebSocket
`hello`; the server stores them so `GET /capabilities` can report availability.

Revision ID: 0026_device_capabilities
Revises: 0025_tts_usage
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026_device_capabilities"
down_revision: str | None = "0025_tts_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "device_keys",
        sa.Column(
            "capabilities",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("device_keys", "capabilities")
