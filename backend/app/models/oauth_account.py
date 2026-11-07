from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UserOAuthAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single external identity (provider account) bound to a local user."""

    __tablename__ = "user_oauth_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index(
            "ux_user_oauth_provider_user",
            "provider",
            "provider_user_id",
            unique=True,
        ),
        Index("ix_user_oauth_user", "user_id"),
    )
