from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ImageUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single generated image, metered for cost reporting.

    Each successful ``generate_image`` tool call inserts one row recording the
    provider, model, image count and the per-image RUB price. The ledger is
    cumulative and never decremented, mirroring ``tts_usage``. A price of 0 is
    still recorded (with ``cost_rub`` 0) so the owner can see that images were
    generated even when no price source was available.
    """

    __tablename__ = "image_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True, nullable=True
    )
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    images: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)

    __table_args__ = (Index("ix_image_usage_user_created", "user_id", "created_at"),)
