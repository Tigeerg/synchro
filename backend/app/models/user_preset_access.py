from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UserPresetAccess(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-user allow-list of catalog presets (Step 2.10.2, item A4).

    Semantics are allow-list based: a user with no rows is unrestricted (every
    catalog preset available), while a user with any rows may only use the
    presets listed here. The platform owner is always unrestricted regardless
    of rows. ``granted_by`` records which admin granted the entry (nullable to
    tolerate removal of the granting user).
    """

    __tablename__ = "user_preset_access"
    __table_args__ = (
        UniqueConstraint("user_id", "preset_key", name="uq_user_preset_access_user_key"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    preset_key: Mapped[str] = mapped_column(String(64), nullable=False)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
