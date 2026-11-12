from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Invite(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A closed-beta invitation key created by the owner (Step 2.10.1).

    Only the SHA-256 ``code_hash`` and the last four characters (``code_hint``)
    are stored; the plaintext code is shown to the owner exactly once when the
    invite is created. The invite is multi-use until ``expires_at`` (None means
    no expiry) or until ``max_uses`` is reached (``0`` means unlimited).
    """

    __tablename__ = "invites"

    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default="byok", server_default="byok"
    )
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Optional default monthly limits applied to a user registered via this invite.
    default_token_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_cost_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index("ix_invites_created_by", "created_by"),
        Index("ix_invites_created_at", "created_at"),
    )
