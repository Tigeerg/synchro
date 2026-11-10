from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SttTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Asynchronous server-side speech recognition job (Step 3.1).

    Long recordings are split into short chunks and recognized in the
    background, so a client can transcribe audio far longer than the Yandex
    short-audio limit (~1 MB / ~30 s) without blocking the request. After
    processing only metadata is kept: ``result_json`` holds ``{text, language,
    segments}`` and ``fragment_count`` the number of chunks that recognized
    speech. The temp ``audio_path`` is nulled once the file is cleaned up.
    """

    __tablename__ = "stt_tasks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # Path to the raw PCM temp file while the job is pending/processing; NULL once
    # cleaned up or when the upload was rejected for being too large.
    audio_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    fragment_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # {text, language, segments:[{start_ms, end_ms, text}]}; set only on success.
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_stt_tasks_user_created", "user_id", "created_at"),
        Index("ix_stt_tasks_status", "status"),
    )
