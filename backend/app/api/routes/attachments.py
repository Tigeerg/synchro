from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.attachment import AttachmentCreate, AttachmentList, AttachmentRead
from app.services.attachments import attach_file, detach_attachment, list_attachments
from app.services.conversations import get_owned_conversation

router = APIRouter(prefix="/conversations", tags=["attachments"])


@router.get("/{conversation_id}/attachments", response_model=AttachmentList)
async def get_attachments(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AttachmentList:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return AttachmentList(items=await list_attachments(session, user, conversation))


@router.post("/{conversation_id}/attachments", response_model=AttachmentRead, status_code=201)
async def post_attachment(
    conversation_id: uuid.UUID,
    payload: AttachmentCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AttachmentRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await attach_file(session, user, conversation, payload.file_id)


@router.delete("/{conversation_id}/attachments/{attachment_id}", status_code=204)
async def remove_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await get_owned_conversation(session, user, conversation_id)
    await detach_attachment(session, user, conversation, attachment_id)
