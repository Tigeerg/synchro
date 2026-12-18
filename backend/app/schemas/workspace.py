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
    version: int = 1
    file_group_id: uuid.UUID | None = None
    replaces_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class WorkspaceFileVersionRead(BaseModel):
    id: uuid.UUID
    version: int
    size_bytes: int
    sha256: str
    mime: str
    created_at: datetime
    is_current: bool


class WorkspaceFileVersionList(BaseModel):
    items: list[WorkspaceFileVersionRead]
    total: int


class WorkspaceLimits(BaseModel):
    max_file_bytes: int
    max_project_bytes: int
    max_files: int


class WorkspaceFileList(BaseModel):
    items: list[WorkspaceFileRead]
    total: int
    used_bytes: int
    limits: WorkspaceLimits
    # Every folder path (all ancestors), including empty folders that exist only
    # as a hidden marker. Lets the UI render an empty/nested tree.
    folders: list[str] = []


class ExtractedText(BaseModel):
    status: Literal["pending", "ready", "failed", "unsupported"]
    text: str | None
    redactions: int
    policy: Literal["secrets", "pii", "strict"]
    meta: dict
    error: str | None


class ExtractTrigger(BaseModel):
    status: Literal["pending", "ready", "failed", "unsupported"]


class ProjectFolderBody(BaseModel):
    folder: str


class ProjectFolderRenameBody(BaseModel):
    old: str
    new: str


class ProjectFileUpdateBody(BaseModel):
    """Move and/or rename one project file (both optional)."""

    folder: str | None = None
    name: str | None = None
