from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ServerConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An encrypted, user-owned SSH connection profile (Step 3.7).

    Auth material (private key, its passphrase, or a password) is stored as
    Fernet ciphertext like provider API keys (2.4) and is never returned by the
    API or shown in chat: the API exposes only ``has_auth``/``auth_kind``.
    """

    __tablename__ = "server_connections"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    username: Mapped[str] = mapped_column(String(120), nullable=False, default="root")
    auth_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="key")
    key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional passphrase that protects the private key itself.
    passphrase_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Auth secret as shown to the owner only ("…abc", ≤ 8 chars), like api_key_hint.
    auth_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Optional owner note (what this server is for); free text, never secrets.
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Reserved for S2/S3 (allowed root directory for SFTP writes, per-command
    # allowlist). Kept as a JSON dict so later steps extend without a migration.
    restrictions: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
