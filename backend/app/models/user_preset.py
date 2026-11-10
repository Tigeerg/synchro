from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class UserPreset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user's own copy of a prompt setup (Idea #16, Step 2.3).

    ``base_preset_key`` references a built-in preset without copying: the built-in
    ``instructions`` are never stored here and are only used server-side when the
    prompt is assembled. ``override_instructions`` is the user's own text (append
    or replace); role composition lives on ``UserPresetRole`` rows.
    """

    __tablename__ = "user_presets"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_preset_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    override_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    replace_instructions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    roles: Mapped[list[UserPresetRole]] = relationship(
        back_populates="preset",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    __table_args__ = (Index("ix_user_presets_user_updated", "user_id", "updated_at"),)


class UserPresetRole(UUIDPrimaryKeyMixin, Base):
    """One role inside a user preset composition.

    Either ``role_key`` (a built-in catalog role) or ``user_role_key`` (the user's
    own role) is set; the other stays NULL. ``extra_skills`` and ``overrides`` are
    the user's own additions — never the base role's content. The resolved role
    prompt is assembled server-side.
    """

    __tablename__ = "user_preset_roles"

    user_preset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_presets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_role_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extra_skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    overrides: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    preset: Mapped[UserPreset] = relationship(back_populates="roles", lazy="raise")


class UserRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user's own role: name + system_prompt (full user-controlled text) + skills.

    The user owns this prompt, so it is not commercial content and may be read
    back by the owner. ``key`` is a short slug, unique per user.
    """

    __tablename__ = "user_roles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    user: Mapped[User] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_user_roles_user_key"),
        Index("ix_user_roles_user_updated", "user_id", "updated_at"),
    )
