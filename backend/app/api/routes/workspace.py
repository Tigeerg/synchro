from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.workspace import WorkspaceFileList, WorkspaceFileRead
from app.services.errors import NotFoundError
from app.services.projects import get_owned_project
from app.services.workspace import (
    create_file,
    delete_file,
    get_owned_file,
    list_files,
    resolve_file_path,
    workspace_to_read,
)

router = APIRouter(tags=["workspace"])


@router.get("/projects/{project_id}/files", response_model=WorkspaceFileList)
async def get_project_files(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkspaceFileList:
    return await list_files(session, user, settings, project_id)


@router.post("/projects/{project_id}/files", response_model=WorkspaceFileRead, status_code=201)
async def post_project_file(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    path: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkspaceFileRead:
    project = await get_owned_project(session, user, project_id)
    row = await create_file(
        session,
        user,
        project,
        settings,
        file,
        file.filename or "",
        file.content_type,
        path,
    )
    return workspace_to_read(row)


@router.get("/projects/{project_id}/files/{file_id}")
async def download_project_file(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> FileResponse:
    row = await get_owned_file(session, user, project_id, file_id)
    disk_path = resolve_file_path(settings, row)
    if not disk_path.is_file():
        raise NotFoundError("file not found")
    safe_name = quote(row.name)
    return FileResponse(
        disk_path,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/projects/{project_id}/files/{file_id}", status_code=204)
async def remove_project_file(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    await delete_file(session, user, settings, project_id, file_id)
