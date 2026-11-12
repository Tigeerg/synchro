from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.chat import Conversation, Tag


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False, default="Owner")
    locale: Mapped[str] = mapped_column(
        String(5), nullable=False, default="ru", server_default="ru"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_owner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    refresh_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Step 2.10: monthly spend limits over model usage (calendar month UTC).
    # NULL means no limit for that dimension.
    monthly_token_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_cost_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # Cumulative usage that survives chat deletion so overall statistics never
    # decrease (Step 2.14 fix). Incremented on every paid model call.
    total_input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_cost_rub: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    # Step 2.10.1: account tier assigned from the invite at registration
    # ("byok" = bring-your-own-key, "managed" = platform key + quotas).
    tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default="byok", server_default="byok"
    )
    # Step 2.10.2: the platform provider key assigned to this user (used for
    # managed/trial accounts). NULL keeps the global .env provider; SET NULL if
    # the provider is ever removed so the account falls back gracefully.
    platform_provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_providers.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # End of the trial window for a "trial" account. NULL means no trial period.
    trial_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The invite (if any) via which this account was created; SET NULL if the
    # invite is ever removed so the account history is not orphaned.
    invite_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("invites.id", ondelete="SET NULL"), index=True, nullable=True
    )
    # Step 2.10: the user's default provider profile, used for chats without an
    # explicit profile and without a project. NULL keeps the global provider.
    default_provider_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_profiles.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # The account-wide default image-generation model, snapshotted onto new chats.
    # NULL keeps the global platform default (settings.default_image_model).
    default_image_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Account-level per-category model preferences (Step 2.6.11). Shape:
    # {category: {"available": [id, ...], "default": id|null}} for the text,
    # images, videos, transcriptions and speech categories. Applied to NEW
    # chats (text/image defaults) and to the chat-settings picker filtering.
    model_preferences: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="raise",
    )
    tags: Mapped[list[Tag]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="raise",
    )
    device_keys: Mapped[list[DeviceKey]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="raise",
    )

    __table_args__ = (
        Index(
            "uq_users_single_owner",
            "is_owner",
            unique=True,
            sqlite_where=text("is_owner = 1"),
            postgresql_where=text("is_owner"),
        ),
    )


class DeviceKey(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "device_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # Step 3.1 (Э5): capability ids the device declared at its last `hello`.
    capabilities: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    user: Mapped[User] = relationship(back_populates="device_keys", lazy="raise")


class RefreshSession(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "refresh_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_jti: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    user: Mapped[User] = relationship(lazy="raise")
