from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_preset
from app.core.config import Settings
from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.attachment import AttachmentRead, normalize_extract_status
from app.services.errors import ConflictError, NotFoundError

# Hidden system project that hosts attachments for chats without a project. It is
# created on first use, excluded from project lists, and never shown to the user.
_SYSTEM_PROJECT_NAME = "Вложения"
_SYSTEM_PROJECT_DESCRIPTION = "Системный проект для вложений чатов без проекта"
_SYSTEM_PRESET_KEY = "personal_assistant"


def _to_read(attachment: ConversationAttachment, file_row: WorkspaceFile) -> AttachmentRead:
    # Generated files in a projectless chat live under ``chat-<id>/`` inside the
    # shared hidden "Вложения" project; strip that internal prefix so the client
    # (and the folder tree) sees the user-facing path.
    path = file_row.path
    prefix = f"chat-{attachment.conversation_id}/"
    if path.startswith(prefix):
        path = path[len(prefix) :]
    return AttachmentRead(
        id=attachment.id,
        file_id=file_row.id,
        name=file_row.name,
        path=path,
        mime=file_row.mime,
        size_bytes=file_row.size_bytes,
        extract_status=normalize_extract_status(file_row.extract_status),
        created_at=attachment.created_at,
        message_id=attachment.message_id,
    )


async def list_attachments(
    session: AsyncSession, user: User, conversation: Conversation
) -> list[AttachmentRead]:
    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == user.id,
            )
            .order_by(WorkspaceFile.sort_order, WorkspaceFile.path)
        )
    ).all()
    return [_to_read(attachment, file_row) for attachment, file_row in rows]


async def get_or_create_attachments_project(
    session: AsyncSession, settings: Settings | None, user: User
) -> Project:
    """Return the user's hidden 'Вложения' system project, creating it once."""
    existing = await session.scalar(
        select(Project).where(Project.user_id == user.id, Project.is_system.is_(True))
    )
    if existing is not None:
        return existing

    preset = get_preset(_SYSTEM_PRESET_KEY)
    if preset is None:
        raise RuntimeError(f"missing preset '{_SYSTEM_PRESET_KEY}' from the catalog")
    keys = list(preset.default_agent_keys)
    project = Project(
        user_id=user.id,
        name=_SYSTEM_PROJECT_NAME,
        description=_SYSTEM_PROJECT_DESCRIPTION,
        preset_key=preset.key,
        default_agent_key=keys[0],
        agent_keys=keys,
        is_system=True,
        mode="files",
    )
    session.add(project)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # A concurrent request may have created it first; reuse that row.
        existing = await session.scalar(
            select(Project).where(Project.user_id == user.id, Project.is_system.is_(True))
        )
        if existing is not None:
            return existing
        raise
    await session.refresh(project)
    return project


async def attach_file(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    file_id: uuid.UUID,
    settings: Settings | None = None,
) -> AttachmentRead:
    # A chat without a project hosts attachments under the hidden system project.
    if conversation.project_id is None:
        allowed_project_id = (await get_or_create_attachments_project(session, settings, user)).id
    else:
        allowed_project_id = conversation.project_id

    # The file must belong to the user and to the scoping project.
    file_row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.user_id == user.id,
            WorkspaceFile.project_id == allowed_project_id,
        )
    )
    if file_row is None:
        raise NotFoundError("file not found")

    existing = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.file_id == file_id,
            ConversationAttachment.user_id == user.id,
            ConversationAttachment.message_id.is_(None),
        )
    )
    if existing is not None:
        # Already an unbound chip in this chat: return it instead of a duplicate.
        return _to_read(existing, file_row)

    attachment = ConversationAttachment(
        conversation_id=conversation.id,
        file_id=file_id,
        user_id=user.id,
    )
    session.add(attachment)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("this file is already attached") from exc
    await session.refresh(attachment)
    return _to_read(attachment, file_row)


async def supersede_unbound_version_attachments(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    file_row: WorkspaceFile,
) -> int:
    """Remove stale unbound attachments of older versions of the same logical file.

    When one turn creates v1 and then edits it to v2 (e.g. two spreadsheet_edit
    calls), both unbound chips would otherwise be bound to the same assistant
    message and the user sees two identical budget.xlsx attachments. Older
    attachments that are already bound to a previous message stay untouched as
    history; only unbound chips in this chat are superseded.
    """
    group_id = getattr(file_row, "file_group_id", None)
    if group_id is None:
        return 0
    stale_ids = (
        await session.scalars(
            select(ConversationAttachment.id)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == user.id,
                ConversationAttachment.message_id.is_(None),
                WorkspaceFile.file_group_id == group_id,
                WorkspaceFile.id != file_row.id,
            )
        )
    ).all()
    if stale_ids:
        await session.execute(
            delete(ConversationAttachment).where(ConversationAttachment.id.in_(stale_ids))
        )
        await session.commit()
    return len(stale_ids)


async def detach_attachment(
    session: AsyncSession, user: User, conversation: Conversation, attachment_id: uuid.UUID
) -> None:
    attachment = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.id == attachment_id,
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("attachment not found")
    await session.delete(attachment)
    await session.commit()
