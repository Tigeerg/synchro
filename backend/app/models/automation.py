from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Provenance of a scheduled prompt: created by the person or by the assistant.
AUTOMATION_CREATED_BY = ("user", "assistant")


class ScheduledPrompt(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A prompt the server runs later (Stage 7, automations).

    One-shot automations have ``interval_seconds = NULL`` and disable themselves
    after firing; repeating ones advance ``next_run_at`` by ``interval_seconds``.
    The scheduler enqueues a normal durable turn, so a due prompt is executed
    even when no browser is open.
    """

    __tablename__ = "scheduled_prompts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # NULL = one-shot; a positive value = repeat every N seconds.
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_scheduled_prompts_due", "enabled", "next_run_at"),
        Index("ix_scheduled_prompts_user_conversation", "user_id", "conversation_id"),
    )
