from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

# Private contract: a project file attached to a conversation. `extract_status`
# mirrors the workspace file but maps the internal "unsupported" state to the
# public "none" values allowed by the frozen AttachmentRead type.
ExtractStatus = Literal["none", "pending", "ready", "failed"]


def normalize_extract_status(raw: str) -> ExtractStatus:
    if raw == "unsupported":
        return "none"
    # "extracting" is an internal in-flight state; expose it to the client as
    # "pending" (BUG-019).
    if raw == "extracting":
        return "pending"
    if raw in ("pending", "ready", "failed"):
        return raw  # type: ignore[return-value]
    return "none"


class AttachmentRead(BaseModel):
    id: uuid.UUID
    file_id: uuid.UUID
    name: str
    path: str
    mime: str
    size_bytes: int
    extract_status: ExtractStatus
    created_at: datetime
    # The user message this attachment was sent with, or None before any send.
    message_id: uuid.UUID | None = None


class AttachmentList(BaseModel):
    items: list[AttachmentRead]


class AttachmentCreate(BaseModel):
    file_id: uuid.UUID


class FileVersionRead(BaseModel):
    """A checkpointed snapshot of a generated file (rollback history)."""

    id: uuid.UUID
    name: str
    path: str
    mime: str
    size_bytes: int
    reason: str
    created_at: datetime


class FileVersionList(BaseModel):
    items: list[FileVersionRead]
