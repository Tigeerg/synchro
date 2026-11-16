from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class NewsItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single news entry fetched from a source.

    ``dedup_hash`` is a hash of the normalised title+url, unique per user, so the
    same story arriving from several sources is stored once.
    """

    __tablename__ = "news_items"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("news_sources.id", ondelete="CASCADE"), index=True, nullable=True
    )
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    topics: Mapped[list | None] = mapped_column(JSON, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        UniqueConstraint("user_id", "dedup_hash", name="uq_news_items_user_dedup"),
        Index("ix_news_items_user_published", "user_id", "published_at"),
    )
