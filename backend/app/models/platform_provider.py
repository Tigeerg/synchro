from __future__ import annotations

from sqlalchemy import JSON, Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PlatformProvider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A platform-wide API provider key owned by the platform owner.

    These are our own provider keys used to serve managed/trial users within
    their quotas (Step 2.10.2). Unlike :class:`ProviderProfile` a key is not
    tied to a user — it is scoped to the platform itself and only the owner
    manages it. The plaintext ``api_key`` never exists at rest or in responses:
    ``api_key_encrypted`` stores Fernet ciphertext and ``api_key_hint`` holds
    the last four characters for display. A per-user reference to a platform
    provider arrives in a later step (A2.3).
    """

    __tablename__ = "platform_providers"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    default_model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    prices: Mapped[dict[str, list[float]]] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
