from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class STTUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single real (non-local) server-side speech recognition, for cost metering.

    Yandex SpeechKit recognition is billed by the minute in Yandex Cloud; this
    ledger lets the owner see how much of their budget each user's voice input
    consumes. It mirrors ``tts_usage`` (cumulative, never decremented). Piper /
    whisper.cpp local recognition is free and is not recorded.

    A price of 0 is still recorded (with ``cost_rub`` 0) so the owner can see
    that audio was recognized even when no price source was configured.
    """

    __tablename__ = "stt_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    # Whole seconds of 16-bit mono PCM sent to the recognition engine.
    seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)

    __table_args__ = (Index("ix_stt_usage_user_created", "user_id", "created_at"),)
