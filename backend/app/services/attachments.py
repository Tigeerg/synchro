from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.attachment import AttachmentRead, normalize_extract_status
from app.services.errors import ConflictError, NotFoundError


def _to_read(attachment: ConversationAttachment, file_row: WorkspaceFile) -> AttachmentRead:
    return AttachmentRead(
        id=attachment.id,
        file_id=file_row.id,
        name=file_row.name,
        path=file_row.path,
        size_bytes=file_row.size_bytes,
        extract_status=normalize_extract_status(file_row.extract_status),
        created_at=attachment.created_at,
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
            .order_by(ConversationAttachment.created_at)
        )
    ).all()
    return [_to_read(attachment, file_row) for attachment, file_row in rows]


async def attach_file(
    session: AsyncSession, user: User, conversation: Conversation, file_id: uuid.UUID
) -> AttachmentRead:
    # A chat not bound to a project cannot host attachments.
    if conversation.project_id is None:
        raise ConflictError("a conversation without a project cannot have attachments")

    # The file must belong to the user and to the chat's project.
    file_row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.user_id == user.id,
            WorkspaceFile.project_id == conversation.project_id,
        )
    )
    if file_row is None:
        raise NotFoundError("file not found")

    existing = await session.scalar(
        select(ConversationAttachment.id).where(
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.file_id == file_id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if existing is not None:
        raise ConflictError("this file is already attached")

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
