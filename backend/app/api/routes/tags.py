from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.chat import TagCreate, TagList, TagRead, TagUpdate
from app.services.conversations import create_tag, delete_tag, list_tags, update_tag

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("", response_model=TagList)
async def get_tags(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TagList:
    return TagList(items=await list_tags(session, user))


@router.post("", response_model=TagRead, status_code=201)
async def post_tag(
    payload: TagCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TagRead:
    return await create_tag(session, user, payload.name, payload.color)


@router.patch("/{tag_id}", response_model=TagRead)
async def patch_tag(
    tag_id: uuid.UUID,
    payload: TagUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TagRead:
    return await update_tag(session, user, tag_id, payload.name, payload.color)


@router.delete("/{tag_id}", status_code=204)
async def remove_tag(
    tag_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_tag(session, user, tag_id)
