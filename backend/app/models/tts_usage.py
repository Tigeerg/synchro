from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TTSUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single real (non-cached) server-side speech synthesis, for cost metering.

    Yandex SpeechKit is billed per character in Yandex Cloud; this ledger lets the
    owner see how much of their budget each user's voice playback consumes. Piper is
    local/free and is not recorded.

    ``cost_rub`` is the equivalent RUB price computed from the configured per-million
    price; Yandex itself invoices separately.
    """

    __tablename__ = "tts_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    voice: Mapped[str] = mapped_column(String(120), nullable=False)
    characters: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)

    __table_args__ = (Index("ix_tts_usage_user_created", "user_id", "created_at"),)
