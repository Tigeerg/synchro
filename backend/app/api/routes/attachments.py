from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from anyio import to_thread
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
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
from app.models.attachment import ConversationAttachment
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.attachment import (
    AttachmentCreate,
    AttachmentList,
    AttachmentRead,
    FileVersionList,
    FileVersionRead,
    normalize_extract_status,
)
from app.schemas.sheet import SheetViewerResponse
from app.schemas.workspace import ExtractedText, WorkspaceFileList, WorkspaceLimits
from app.services.attachments import (
    attach_file,
    detach_attachment,
    get_or_create_attachments_project,
    list_attachments,
)
from app.services.conversations import get_owned_conversation
from app.services.document_extract import is_extractable
from app.services.errors import NotFoundError, ValidationError
from app.services.projects import get_owned_project
from app.services.spreadsheet import SpreadsheetError, SpreadsheetTooLargeError
from app.services.spreadsheet_runner import (
    SpreadsheetProcessError,
    build_sheet_view,
)
from app.services.svg_export import SvgExportUnavailable, render_svg_to_file
from app.services.workspace import (
    create_file,
    current_version_condition,
    list_files,
    path_starts_with,
    resolve_file_path,
    workspace_to_read,
)
from app.services.workspace import (
    delete_file as delete_workspace_file,
)
from app.services.workspace_extract import (
    TEXT_CACHE_CONTROL,
    build_extracted_text,
    extracted_text_etag,
    page_extracted_text,
    schedule_file_extraction,
    schedule_reconcile,
)
from app.skills.diagrams import render_drawio_xml, render_svg_diagram

# MIME stored by the diagram generators (handlers._CD_MIME); used to accept a
# plain SVG attachment for export when no canonical model is stored.
_SVG_MIME = "image/svg+xml"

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
        attached_ids = select(ConversationAttachment.file_id).where(
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
        # Include the chat's own namespace so a detached file remains visible in
        # "Файлы чата" (BUG-028); plus legacy root files attached to the chat.
        from sqlalchemy import or_

        prefix = f"chat-{conversation.id}/"
        rows = list(
            await session.scalars(
                select(WorkspaceFile)
                .where(
                    WorkspaceFile.user_id == user.id,
                    WorkspaceFile.name != ".keep",
                    current_version_condition(),
                    or_(
                        path_starts_with(prefix),
                        WorkspaceFile.id.in_(attached_ids),
                    ),
                )
                .order_by(WorkspaceFile.sort_order, WorkspaceFile.path)
            )
        )
        group_ids = [row.file_group_id for row in rows]
        used = (
            await session.scalar(
                select(func.coalesce(func.sum(WorkspaceFile.size_bytes), 0)).where(
                    WorkspaceFile.user_id == user.id,
                    WorkspaceFile.file_group_id.in_(group_ids),
                )
            )
            if group_ids
            else 0
        ) or 0
        # Lazy reconciliation (BUG-019): schedule a guarded pass if any file is stuck.
        schedule_reconcile(request.app.state.db, settings)
        return WorkspaceFileList(
            items=[workspace_to_read(row) for row in rows],
            total=len(rows),
            used_bytes=used,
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
) -> AttachmentRead:
    # Upload lands in the chat's project, or in the hidden system project when
    # the chat has no project, then the file is attached to the chat.
    conversation = await get_owned_conversation(session, user, conversation_id)
    if conversation.project_id is None:
        project = await get_or_create_attachments_project(session, settings, user)
    else:
        project = await get_owned_project(session, user, conversation.project_id)
    # Namespace uploads per chat in the shared hidden project so two projectless
    # chats never collide on the same file name (and never attach each other's
    # file); generated files already live under ``chat-<id>/``.
    folder = f"chat-{conversation.id}" if conversation.project_id is None else None
    # create_file reuses the current file for the same path + sha256 (so a
    # re-upload after detach returns the existing file) and auto-suffixes a
    # different content under an occupied name.
    row = await create_file(
        session,
        user,
        project,
        settings,
        file,
        file.filename or "",
        file.content_type,
        folder,
    )
    if is_extractable(row.name) and row.extract_status != "ready":
        # Fire-and-forget background task: it must NOT be tied to the HTTP
        # response (BackgroundTasks previously kept the upload response open
        # while parsing/summarising and could leave files stuck in "Готовится").
        await schedule_file_extraction(request.app.state.db, settings, user.id, project.id, row.id)
    return await attach_file(session, user, conversation, row.id, settings)


@router.post(
    "/{conversation_id}/attachments/{attachment_id}/retry-extract",
    response_model=AttachmentRead,
)
async def retry_attachment_extraction(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AttachmentRead:
    """Re-run background text extraction for a failed/pending attachment."""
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
    if not is_extractable(file_row.name):
        raise ValidationError("этот файл не поддерживает извлечение текста")
    if file_row.extract_status == "extracting":
        # A live extraction may be running or stale; reconciliation owns stale
        # rows. Restarting immediately could duplicate work.
        pass
    elif file_row.extract_status != "ready":
        await schedule_file_extraction(
            request.app.state.db, settings, user.id, file_row.project_id, file_row.id
        )
    payload = await list_attachments(session, user, conversation)
    for item in payload:
        if item.id == attachment.id:
            return item
    return AttachmentRead(
        id=attachment.id,
        file_id=file_row.id,
        name=file_row.name,
        path=file_row.path,
        mime=file_row.mime,
        size_bytes=file_row.size_bytes,
        extract_status=normalize_extract_status(file_row.extract_status),
        created_at=attachment.created_at,
        message_id=attachment.message_id,
    )


@router.get("/{conversation_id}/attachments/{attachment_id}/download")
async def download_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> FileResponse:
    """Download an attached file's bytes.

    Works for chats with and without a project (attachments for projectless
    chats live under the hidden "Вложения" project), unlike the project file
    endpoint which needs a project id.
    """
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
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
    request: Request,
    response: Response,
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=200_000),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> ExtractedText | Response:
    """The anonymised extracted text the model sees for an attached file."""
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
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
    data = build_extracted_text(file_row)
    etag = extracted_text_etag(file_row, data, offset, limit)
    if_none_match = request.headers.get("if-none-match")
    cache_headers = {"ETag": etag, "Cache-Control": TEXT_CACHE_CONTROL}
    if if_none_match == etag:
        return Response(status_code=304, headers=cache_headers)
    response.headers.update(cache_headers)
    return page_extracted_text(data, offset, limit)


@router.get(
    "/{conversation_id}/attachments/{attachment_id}/sheet",
    response_model=SheetViewerResponse,
)
async def get_attachment_sheet(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> SheetViewerResponse:
    """Structured spreadsheet view (XLSX/CSV) for the table viewer (T1)."""
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)
    try:
        payload = await build_sheet_view(file_row, settings)
    except SpreadsheetTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (SpreadsheetError, SpreadsheetProcessError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("file not found") from exc
    return SheetViewerResponse(**payload)


# --- canonical diagram model (D2/D3) --------------------------------------------


class DiagramReplaceBody(BaseModel):
    """Body for POST .../diagram/replace: exactly one of drawio or model."""

    drawio: str | None = None
    model: dict | None = None


async def _get_diagram_file(
    session: AsyncSession, user: User, conversation_id: uuid.UUID, attachment_id: uuid.UUID
) -> WorkspaceFile:
    """Resolve an attached file belonging to the conversation and the user.

    Mirrors ``download_attachment`` ownership: the attachment must belong to the
    conversation AND the caller, and the underlying file must belong to the
    caller. Any violation is reported as 404 so an attacker cannot probe.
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
    return file_row


@router.get("/{conversation_id}/attachments/{attachment_id}/diagram")
async def get_diagram_model(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Return the canonical diagram model stored on the attachment's file."""
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)
    if file_row.diagram_model is None:
        raise NotFoundError("no diagram model")
    return file_row.diagram_model


@router.get("/{conversation_id}/attachments/{attachment_id}/diagram/svg")
async def render_diagram_svg(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Regenerate the SVG fresh from the stored canonical model."""
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)
    model = file_row.diagram_model
    if model is None:
        raise NotFoundError("no diagram model")
    svg, _width, _height = render_svg_diagram(
        str(model.get("title") or "схема"),
        [dict(node) for node in model.get("nodes") or []],
        [dict(edge) for edge in model.get("edges") or []],
        str(model.get("direction") or "vertical"),
    )
    return Response(content=svg, media_type="image/svg+xml")


@router.get("/{conversation_id}/attachments/{attachment_id}/diagram/drawio")
async def download_diagram_drawio(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Serve a freshly regenerated .drawio from the stored canonical model."""
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)
    model = file_row.diagram_model
    if model is None:
        raise NotFoundError("no diagram model")
    drawio = render_drawio_xml(
        str(model.get("title") or "схема"),
        [dict(node) for node in model.get("nodes") or []],
        [dict(edge) for edge in model.get("edges") or []],
    )
    safe_name = quote(f"{model.get('title') or 'diagram'}.drawio")
    return Response(
        content=drawio,
        media_type="application/vnd.jgraph.mxfile",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{conversation_id}/attachments/{attachment_id}/export")
async def export_attachment_image(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    fmt: Literal["png", "pdf"] = Query("png"),
    format_alias: Literal["png", "pdf"] | None = Query(default=None, alias="format"),
    scale: float = Query(0.0, ge=0.1, le=8.0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_doc_rate_limiter),
) -> FileResponse:
    """Server-side render of an attached SVG schema into PNG/PDF (BUG-022).

    The SVG source is the canonical diagram model when present, otherwise the
    stored blob; external resources are never fetched. The result is cached by
    content hash (dedup) in a hidden TTL cache and never counted against
    quotas or the workspace.
    """
    # Accept both `fmt` and `format` so a client never gets PNG bytes saved as
    # a .pdf (BUG-030).
    if format_alias is not None:
        fmt = format_alias
    enforce(limiter, f"{rate_limit_key(SCOPE_DOCUMENTS, client_ip(request))}:{user.id}")
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)
    if file_row.diagram_model is not None:
        model = file_row.diagram_model
        svg, _width, _height = render_svg_diagram(
            str(model.get("title") or "схема"),
            [dict(node) for node in model.get("nodes") or []],
            [dict(edge) for edge in model.get("edges") or []],
            str(model.get("direction") or "vertical"),
        )
        svg_bytes = svg.encode("utf-8")
    else:
        if file_row.mime != _SVG_MIME and not file_row.name.lower().endswith(".svg"):
            raise HTTPException(status_code=422, detail="вложение не является SVG-схемой")
        disk_path = resolve_file_path(settings, file_row)
        if not disk_path.is_file():
            raise NotFoundError("file not found")
        svg_bytes = disk_path.read_bytes()
    if len(svg_bytes) > settings.export_max_svg_bytes:
        raise HTTPException(status_code=413, detail="SVG слишком большой для экспорта")

    effective_scale = scale if scale > 0 else settings.export_default_scale
    try:
        out = await render_svg_to_file(
            svg_bytes,
            fmt,
            cache_dir=Path(settings.export_cache_dir),
            ttl_hours=settings.export_cache_ttl_hours,
            scale=effective_scale,
        )
    except SvgExportUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    stem = Path(file_row.name).stem or "schema"
    media = "image/png" if fmt == "png" else "application/pdf"
    return FileResponse(
        out,
        media_type=media,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{stem}.{fmt}')}",
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _write_file_bytes(path, data: bytes) -> int:
    path.write_bytes(data)
    return len(data)


@router.post("/{conversation_id}/attachments/{attachment_id}/diagram/replace")
async def replace_diagram_model(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    body: DiagramReplaceBody,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Round-trip edits back: replace the stored canonical model in place.

    Accepts ``{drawio: "<xml>"}`` (parsed with ``parse_drawio_to_model``) or
    ``{model: {canonical}}``. Both are validated against the ``create_drawio``
    limits, the stored ``diagram_model`` and the file's .drawio bytes are
    updated, and the canonical model after the round-trip is returned.
    """
    file_row = await _get_diagram_file(session, user, conversation_id, attachment_id)

    from app.services.diagram_roundtrip import (
        DiagramParseError,
        normalize_model,
        parse_drawio_to_model,
    )

    if (body.drawio is not None) == (body.model is not None):
        raise HTTPException(status_code=422, detail="provide exactly one of 'drawio' or 'model'")
    try:
        if body.drawio is not None:
            canonical = normalize_model(parse_drawio_to_model(body.drawio))
        else:
            canonical = normalize_model(body.model)
    except DiagramParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Keep the attachment's bytes consistent with the canonical source AND with
    # its own format: a `.svg` attachment must stay a real SVG (regenerated), a
    # `.drawio` attachment stays drawio XML. Writing drawio XML into a .svg file
    # would corrupt the image on download/preview.
    name = (file_row.name or "").lower()
    if name.endswith(".svg"):
        svg, _w, _h = render_svg_diagram(
            canonical["title"],
            canonical["nodes"],
            canonical["edges"],
            canonical.get("direction") or "vertical",
        )
        new_bytes = svg.encode("utf-8")
    else:
        new_bytes = render_drawio_xml(
            canonical["title"], canonical["nodes"], canonical["edges"]
        ).encode("utf-8")
    file_row.diagram_model = canonical
    file_row.size_bytes = await to_thread.run_sync(
        _write_file_bytes, resolve_file_path(settings, file_row), new_bytes
    )
    file_row.sha256 = hashlib.sha256(new_bytes).hexdigest()
    await session.commit()
    return canonical


@router.delete("/{conversation_id}/attachments/{attachment_id}", status_code=204)
async def remove_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await get_owned_conversation(session, user, conversation_id)
    await detach_attachment(session, user, conversation, attachment_id)


@router.get(
    "/{conversation_id}/attachments/versions",
    response_model=FileVersionList,
)
async def list_attachment_versions(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FileVersionList:
    """Checkpointed versions of generated files in this chat (for rollback)."""
    from app.services.file_versions import list_versions

    await get_owned_conversation(session, user, conversation_id)
    rows = await list_versions(session, user, conversation_id)
    return FileVersionList(
        items=[
            FileVersionRead(
                id=row.id,
                name=row.name,
                path=row.path,
                mime=row.mime,
                size_bytes=row.size_bytes,
                reason=row.reason,
                created_at=row.created_at,
            )
            for row in rows
        ]
    )


@router.post(
    "/{conversation_id}/attachments/versions/{version_id}/restore",
    response_model=AttachmentRead,
    status_code=201,
)
async def restore_attachment_version(
    conversation_id: uuid.UUID,
    version_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AttachmentRead:
    """Restore a checkpointed version as a new file attached to this chat."""
    from app.services.file_versions import get_owned_version, restore_version

    conversation = await get_owned_conversation(session, user, conversation_id)
    version = await get_owned_version(session, user, conversation_id, version_id)
    project = await get_owned_project(session, user, version.project_id)
    file_row = await restore_version(session, settings, user, project, version)
    return await attach_file(session, user, conversation, file_row.id, settings)


# --- folders (implicit, marker-based) and file move (chat files panel) -------

# An empty folder has no row of its own (folders are implicit paths), so a tiny
# hidden marker ``.keep`` represents it. Marker rows are filtered out of listings.
_FOLDER_MARKER = ".keep"


class FolderBody(BaseModel):
    folder: str


class FileMoveBody(BaseModel):
    folder: str | None = None
    # Optional new file name (rename) — omit to keep the current name.
    name: str | None = None


def _normalize_folder(value: str | None) -> str:
    cleaned = (value or "").strip().replace("\\", "/").strip("/")
    if not cleaned:
        return ""
    if any(part in ("", ".", "..") for part in cleaned.split("/")):
        raise ValidationError("invalid folder")
    return cleaned


def _chat_prefix(conversation) -> str:
    return "" if conversation.project_id is not None else f"chat-{conversation.id}/"


async def _chat_project(session, user, conversation, settings):
    if conversation.project_id is None:
        return await get_or_create_attachments_project(session, settings, user)
    return await get_owned_project(session, user, conversation.project_id)


@router.post("/{conversation_id}/folders", status_code=201)
async def create_chat_folder(
    conversation_id: uuid.UUID,
    body: FolderBody,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Create an (implicit) folder for this chat/project via a hidden marker."""
    from app.services.workspace import create_folder

    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    prefix = _chat_prefix(conversation)
    file_row = await create_folder(
        session, user, project, settings, _normalize_folder(body.folder), prefix=prefix
    )
    if conversation.project_id is None:
        # The chat panel lists attachments, so attach the marker; the UI
        # hides the marker row but keeps its folder visible.
        await attach_file(session, user, conversation, file_row.id, settings)
    return {"folder": _normalize_folder(body.folder)}


class FolderRenameBody(BaseModel):
    old: str
    new: str


@router.patch("/{conversation_id}/folders", status_code=204)
async def rename_chat_folder(
    conversation_id: uuid.UUID,
    body: FolderRenameBody,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Rename a folder (moves every file, including the empty-folder marker)."""
    from app.services.workspace import rename_workspace_folder

    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    await rename_workspace_folder(
        session,
        user,
        project.id,
        _normalize_folder(body.old),
        _normalize_folder(body.new),
        prefix=_chat_prefix(conversation),
    )


@router.patch("/{conversation_id}/files/{file_id}")
async def move_chat_file(
    conversation_id: uuid.UUID,
    file_id: uuid.UUID,
    body: FileMoveBody,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Move a chat/project file into a folder (or to the root)."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    row = await session.get(WorkspaceFile, file_id)
    if row is None or row.user_id != user.id or row.project_id != project.id:
        raise NotFoundError("file not found")
    prefix = _chat_prefix(conversation)
    if conversation.project_id is None and not row.path.startswith(prefix):
        attached = await session.scalar(
            select(ConversationAttachment.id).where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.file_id == row.id,
            )
        )
        if attached is None:
            raise NotFoundError("file not found")
    # `folder` omitted (None) keeps the file in its current folder (rename);
    # an explicit empty string moves it to the root.
    from app.services.workspace import move_workspace_file

    row = await move_workspace_file(
        session,
        user,
        project.id,
        row.id,
        folder=body.folder,
        name=body.name,
        prefix=prefix,
    )
    display = row.path[len(prefix) :] if prefix and row.path.startswith(prefix) else row.path
    return {"path": display}


class ReorderBody(BaseModel):
    ordered_ids: list[uuid.UUID]


@router.post("/{conversation_id}/files/reorder", status_code=204)
async def reorder_chat_files(
    conversation_id: uuid.UUID,
    body: ReorderBody,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Persist a manual display order (drag-and-drop) for this chat's files."""
    from sqlalchemy import or_

    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    prefix = _chat_prefix(conversation)
    conditions = [
        WorkspaceFile.project_id == project.id,
        WorkspaceFile.user_id == user.id,
        WorkspaceFile.name != ".keep",
        current_version_condition(),
    ]
    if conversation.project_id is None:
        attached_ids = select(ConversationAttachment.file_id).where(
            ConversationAttachment.conversation_id == conversation.id
        )
        conditions.append(
            or_(
                path_starts_with(prefix),
                WorkspaceFile.id.in_(attached_ids),
            )
        )
    allowed = set((await session.scalars(select(WorkspaceFile.id).where(*conditions))).all())
    for index, file_id in enumerate(body.ordered_ids):
        if file_id not in allowed:
            continue
        row = await session.get(WorkspaceFile, file_id)
        if row is not None:
            row.sort_order = index
    await session.commit()


@router.delete("/{conversation_id}/files/{file_id}", status_code=204)
async def delete_chat_file(
    conversation_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Delete a single chat/project file (destructive; the UI confirms)."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    row = await session.get(WorkspaceFile, file_id)
    if row is None or row.user_id != user.id or row.project_id != project.id:
        raise NotFoundError("file not found")
    prefix = _chat_prefix(conversation)
    if conversation.project_id is None and not row.path.startswith(prefix):
        attached = await session.scalar(
            select(ConversationAttachment.id).where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.file_id == row.id,
            )
        )
        if attached is None:
            raise NotFoundError("file not found")
    await delete_workspace_file(session, user, settings, project.id, file_id)


@router.delete("/{conversation_id}/folders", status_code=204)
async def delete_chat_folder(
    conversation_id: uuid.UUID,
    folder: str = Query(..., min_length=1, max_length=500),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Delete a folder and every file inside it (destructive; UI confirms)."""
    from app.services.workspace import delete_workspace_folder

    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await _chat_project(session, user, conversation, settings)
    await delete_workspace_folder(
        session,
        user,
        settings,
        project.id,
        _normalize_folder(folder),
        prefix=_chat_prefix(conversation),
    )
