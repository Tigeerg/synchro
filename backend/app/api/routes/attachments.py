from __future__ import annotations

import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.attachment import ConversationAttachment
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.attachment import AttachmentCreate, AttachmentList, AttachmentRead
from app.schemas.workspace import ExtractedText, WorkspaceFileList, WorkspaceLimits
from app.services.attachments import (
    attach_file,
    detach_attachment,
    get_or_create_attachments_project,
    list_attachments,
)
from app.services.conversations import get_owned_conversation
from app.services.document_docx import legacy_doc_to_docx
from app.services.document_extract import is_extractable
from app.services.document_html import legacy_doc_to_html
from app.services.errors import ConflictError, NotFoundError
from app.services.projects import get_owned_project
from app.services.workspace import (
    create_file,
    list_files,
    normalize_path,
    resolve_file_path,
    workspace_to_read,
)
from app.services.workspace_extract import (
    auto_extract,
    build_extracted_text,
    schedule_reconcile,
)

router = APIRouter(prefix="/conversations", tags=["attachments"])


@router.get("/{conversation_id}/attachments", response_model=AttachmentList)
async def get_attachments(
    request: Request,
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AttachmentList:
    conversation = await get_owned_conversation(session, user, conversation_id)
    items = await list_attachments(session, user, conversation)
    # Lazy reconciliation (BUG-019): schedule a guarded pass if any attachment is
    # stuck in "pending"; the request itself never blocks on the worker.
    schedule_reconcile(request.app.state.db, settings)
    return AttachmentList(items=items)


@router.get("/{conversation_id}/attachments/files", response_model=WorkspaceFileList)
async def get_attachment_files(
    request: Request,
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkspaceFileList:
    """Files the chat can attach: its project's files, or the hidden "Вложения"
    project for a chat without a project, so previously uploaded files can be
    reattached without uploading again."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    if conversation.project_id is None:
        # A chat without a project must not surface files from every other
        # projectless chat (they share the hidden "Вложения" project); list only
        # the files attached to this conversation.
        rows = list(
            await session.scalars(
                select(WorkspaceFile)
                .join(ConversationAttachment, ConversationAttachment.file_id == WorkspaceFile.id)
                .where(
                    ConversationAttachment.conversation_id == conversation.id,
                    ConversationAttachment.user_id == user.id,
                    WorkspaceFile.user_id == user.id,
                )
                .order_by(WorkspaceFile.path)
                .distinct()
            )
        )
        # Lazy reconciliation (BUG-019): schedule a guarded pass if any file is stuck.
        schedule_reconcile(request.app.state.db, settings)
        return WorkspaceFileList(
            items=[workspace_to_read(row) for row in rows],
            total=len(rows),
            used_bytes=sum(row.size_bytes for row in rows),
            limits=WorkspaceLimits(
                max_file_bytes=settings.workspace_max_file_bytes,
                max_project_bytes=settings.workspace_max_project_bytes,
                max_files=settings.workspace_max_files_per_project,
            ),
        )
    project = await get_owned_project(session, user, conversation.project_id)
    # Lazy reconciliation (BUG-019): schedule a guarded pass if any file is stuck.
    schedule_reconcile(request.app.state.db, settings)
    return await list_files(session, user, settings, project.id)


@router.post("/{conversation_id}/attachments", response_model=AttachmentRead, status_code=201)
async def post_attachment(
    conversation_id: uuid.UUID,
    payload: AttachmentCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AttachmentRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await attach_file(session, user, conversation, payload.file_id)


@router.post(
    "/{conversation_id}/attachments/upload", response_model=AttachmentRead, status_code=201
)
async def upload_attachment(
    request: Request,
    conversation_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    background_tasks: BackgroundTasks = BackgroundTasks,
) -> AttachmentRead:
    # Upload lands in the chat's project, or in the hidden system project when
    # the chat has no project, then the file is attached to the chat.
    conversation = await get_owned_conversation(session, user, conversation_id)
    if conversation.project_id is None:
        project = await get_or_create_attachments_project(session, settings, user)
    else:
        project = await get_owned_project(session, user, conversation.project_id)
    row = None
    try:
        row = await create_file(
            session,
            user,
            project,
            settings,
            file,
            file.filename or "",
            file.content_type,
            None,
        )
    except ConflictError:
        # Re-uploading a previously detached file must not fail: the file still
        # lives in the project, so attach the existing one instead.
        path, _name = normalize_path(None, file.filename or "")
        existing = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.path == path,
                WorkspaceFile.user_id == user.id,
            )
        )
        if existing is None:
            raise
        row = existing
    if is_extractable(row.name) and row.extract_status != "ready":
        background_tasks.add_task(
            auto_extract, request.app.state.db, settings, user.id, project.id, row.id
        )
    return await attach_file(session, user, conversation, row.id, settings)


@router.get("/{conversation_id}/attachments/{attachment_id}/download")
async def download_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> FileResponse:
    """Download an attached file's bytes.

    Works for chats with and without a project (attachments for projectless
    chats live under the hidden "Вложения" project), unlike the project file
    endpoint which needs a project id.
    """
    conversation = await get_owned_conversation(session, user, conversation_id)
    attachment = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.id == attachment_id,
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("attachment not found")
    file_row = await session.get(WorkspaceFile, attachment.file_id)
    if file_row is None or file_row.user_id != user.id:
        raise NotFoundError("file not found")
    disk_path = resolve_file_path(settings, file_row)
    if not disk_path.is_file():
        raise NotFoundError("file not found")
    safe_name = quote(file_row.name)
    return FileResponse(
        disk_path,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{conversation_id}/attachments/{attachment_id}/text", response_model=ExtractedText)
async def get_attachment_text(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ExtractedText:
    """The anonymised extracted text the model sees for an attached file."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    attachment = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.id == attachment_id,
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("attachment not found")
    file_row = await session.get(WorkspaceFile, attachment.file_id)
    if file_row is None or file_row.user_id != user.id:
        raise NotFoundError("file not found")
    return build_extracted_text(file_row)


@router.get("/{conversation_id}/attachments/{attachment_id}/preview")
async def get_attachment_html_preview(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str | None]:
    """Faithful HTML preview for a legacy ``.doc`` attachment (wvHtml)."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    attachment = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.id == attachment_id,
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("attachment not found")
    file_row = await session.get(WorkspaceFile, attachment.file_id)
    if file_row is None or file_row.user_id != user.id:
        raise NotFoundError("file not found")
    if Path(file_row.name).suffix.lower() != ".doc":
        raise NotFoundError("preview not available")
    disk_path = resolve_file_path(settings, file_row)
    if not disk_path.is_file():
        raise NotFoundError("file not found")
    html = await run_in_threadpool(legacy_doc_to_html, disk_path)
    if html is None:
        raise NotFoundError("preview not available")
    return {"html": html}


@router.get("/{conversation_id}/attachments/{attachment_id}/preview-docx")
async def get_attachment_docx_preview(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Faithful ``.docx`` for a legacy ``.doc`` attachment (LibreOffice).

    The client renders the returned ``.docx`` with ``docx-preview`` so the
    layout (fonts, indents, tabs, tables) matches the original — no PDF.
    """
    conversation = await get_owned_conversation(session, user, conversation_id)
    attachment = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.id == attachment_id,
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("attachment not found")
    file_row = await session.get(WorkspaceFile, attachment.file_id)
    if file_row is None or file_row.user_id != user.id:
        raise NotFoundError("file not found")
    if Path(file_row.name).suffix.lower() != ".doc":
        raise NotFoundError("preview not available")
    disk_path = resolve_file_path(settings, file_row)
    if not disk_path.is_file():
        raise NotFoundError("file not found")
    docx = await run_in_threadpool(legacy_doc_to_docx, disk_path)
    if docx is None:
        raise NotFoundError("preview not available")
    return Response(
        content=docx,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/{conversation_id}/attachments/{attachment_id}", status_code=204)
async def remove_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await get_owned_conversation(session, user, conversation_id)
    await detach_attachment(session, user, conversation, attachment_id)
