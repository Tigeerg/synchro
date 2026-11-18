from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    client_ip,
    get_app_settings,
    get_current_user,
    get_doc_rate_limiter,
    get_session,
)
from app.core.config import Settings
from app.core.rate_limit import SCOPE_DOCUMENTS, InMemoryRateLimiter, enforce, rate_limit_key
from app.models.user import User
from app.schemas.workspace import (
    ExtractedText,
    ExtractTrigger,
    WorkspaceFileList,
    WorkspaceFileRead,
)
from app.services.document_extract import is_extractable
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
from app.services.workspace_extract import (
    TEXT_CACHE_CONTROL,
    auto_extract,
    build_extracted_text,
    extracted_text_etag,
    page_extracted_text,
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
    request: Request,
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    path: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    background_tasks: BackgroundTasks = BackgroundTasks,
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
    # Auto-start extraction for supported documents right after a successful
    # upload; the isolated subprocess runs in the background.
    if is_extractable(row.name):
        background_tasks.add_task(
            auto_extract, request.app.state.db, settings, user.id, project.id, row.id
        )
    return workspace_to_read(row)


@router.get("/projects/{project_id}/files/{file_id}")
async def download_project_file(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> FileResponse:
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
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


@router.post(
    "/projects/{project_id}/files/{file_id}/extract",
    response_model=ExtractTrigger,
    status_code=202,
)
async def extract_project_file(
    request: Request,
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    background_tasks: BackgroundTasks = BackgroundTasks,
) -> ExtractTrigger:
    # Validate ownership (404 for others) before scheduling; the extraction
    # itself runs in the background so the request never blocks on the worker.
    await get_owned_file(session, user, project_id, file_id)
    background_tasks.add_task(
        auto_extract, request.app.state.db, settings, user.id, project_id, file_id
    )
    return ExtractTrigger(status="pending")


@router.get(
    "/projects/{project_id}/files/{file_id}/text",
    response_model=ExtractedText,
)
async def get_project_file_text(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    request: Request,
    response: Response,
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=200_000),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> ExtractedText | Response:
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
    row = await get_owned_file(session, user, project_id, file_id)
    data = build_extracted_text(row)
    etag = extracted_text_etag(row, data, offset, limit)
    cache_headers = {"ETag": etag, "Cache-Control": TEXT_CACHE_CONTROL}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=cache_headers)
    response.headers.update(cache_headers)
    return page_extracted_text(data, offset, limit)
