from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class WorkspaceFileRead(BaseModel):
    id: uuid.UUID
    path: str
    name: str
    mime: str
    size_bytes: int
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
