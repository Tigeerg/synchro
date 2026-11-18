from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class LLMAuxUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Timestamped ledger for auxiliary LLM calls not tied to a chat Message.

    Chat-title generation and file-summary (conspect) calls are real provider
    spend but produce no ``messages`` row, so they were missing from the monthly
    quota basis (BUG-025 p1). This table records each such call with a
    ``created_at`` so ``quotas.month_usage`` can include it. Cumulative and never
    decremented; ``conversation_id`` is NULL for file summaries.
    """

    __tablename__ = "llm_aux_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True, nullable=True
    )
    # "title" (chat naming) or "summary" (file conspect).
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)

    __table_args__ = (Index("ix_llm_aux_usage_user_created", "user_id", "created_at"),)
