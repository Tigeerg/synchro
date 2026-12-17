from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class DocChunk(UUIDPrimaryKeyMixin, Base):
    """A stored document fragment for future retrieval (RAG step 5.1).

    Chunks are built from the anonymised text (fallback: raw extracted text),
    carry 1-based line numbers in the source text and are replaced atomically
    on re-index. They are scoped by user and file and removed with the file.
    """

    __tablename__ = "doc_chunks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace_files.id", ondelete="CASCADE"), nullable=False
    )
    chunk_no: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_doc_chunks_user_id", "user_id"),
        Index("ix_doc_chunks_file_id", "file_id"),
        Index("ux_doc_chunks_file_chunk", "file_id", "chunk_no", unique=True),
    )
