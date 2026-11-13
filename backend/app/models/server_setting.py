from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ServerSetting(Base):
    """A single server setting stored as one row per key (Step A5.3).

    ``server_settings`` is a single-row-per-key KV store: ``key`` is the primary
    key (max 32 chars per the admin API contract) and ``value`` holds the JSON
    value (a bool, string or number). Only the owner edits these from the admin
    panel; the effective values are computed by interpolating these rows over
    the built-in defaults (``app/services/server_settings.py``), with
    ``invite_only`` additionally falling back to the ``SYNCHRO_INVITE_ONLY`` env
    variable when no row exists.
    """

    __tablename__ = "server_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
