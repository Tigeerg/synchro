from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Source kinds (Step 4.5, Э2). Only ``rss`` is fetched automatically for now;
# the others are reserved for later stages (site scraping, email digests, Telegram).
NEWS_SOURCE_KINDS = ("rss", "url", "email", "telegram")


class NewsSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A news feed/subscription a user follows (RSS/Atom first).

    ``topics`` is a free-form list of tags/keywords used to filter and group the
    digest; ``enabled`` lets the user pause a source without deleting it.
    """

    __tablename__ = "news_sources"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="rss")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    topics: Mapped[list | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_news_sources_user_enabled", "user_id", "enabled"),)
