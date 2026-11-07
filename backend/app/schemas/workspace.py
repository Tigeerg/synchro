from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class WorkspaceFileRead(BaseModel):
    id: uuid.UUID
    path: str
    name: str
    mime: str
    size_bytes: int
    extract_status: str = "pending"
    extract_error: str | None = None
    created_at: datetime
    updated_at: datetime


class WorkspaceLimits(BaseModel):
    max_file_bytes: int
    max_project_bytes: int
    max_files: int


class WorkspaceFileList(BaseModel):
    items: list[WorkspaceFileRead]
    total: int
    used_bytes: int
    limits: WorkspaceLimits


class ExtractedText(BaseModel):
    status: Literal["pending", "ready", "failed", "unsupported"]
    text: str | None
    redactions: int
    policy: Literal["secrets", "pii", "strict"]
    meta: dict
    error: str | None


class ExtractTrigger(BaseModel):
    status: Literal["pending", "ready", "failed", "unsupported"]
