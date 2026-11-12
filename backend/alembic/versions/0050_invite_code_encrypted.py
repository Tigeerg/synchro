"""Store the invite code recoverably (Fernet-encrypted).

Previously only the SHA-256 code hash and the last four characters were kept,
so the plaintext code could never be shown again after creation. Now the code
is also stored Fernet-encrypted in ``invites.code_encrypted`` (a nullable Text
column) so the owner can copy it later. The column is nullable: when no master
key (SYNCHRO_SECRETS_KEY) is configured at creation time it is left NULL and
the code stays shown once only. The hash remains the lookup key at redemption.

Revision ID: 0050_invite_code_encrypted
Revises: 0049_provider_billing
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0050_invite_code_encrypted"
down_revision: str | None = "0049_provider_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("invites", sa.Column("code_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("invites", "code_encrypted")
