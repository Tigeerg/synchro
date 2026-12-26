from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.models.user_memory import UserMemory
from app.services import user_memory
from app.services.errors import ValidationError

router = APIRouter(prefix="/memories", tags=["memories"])


class MemoryRead(BaseModel):
    id: uuid.UUID
    content: str
    kind: str
    project_id: uuid.UUID | None = None
    source: str
    created_at: datetime
    updated_at: datetime


class MemoryList(BaseModel):
    items: list[MemoryRead]


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    kind: Literal["fact", "preference", "decision"] = "fact"
    project_id: uuid.UUID | None = None


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=500)
    kind: Literal["fact", "preference", "decision"] | None = None


def _to_read(row: UserMemory) -> MemoryRead:
    return MemoryRead(
        id=row.id,
        content=row.content,
        kind=row.kind,
        project_id=row.project_id,
        source=row.source,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("", response_model=MemoryList)
async def list_memories(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MemoryList:
    rows = await user_memory.list_memories(session, user.id)
    return MemoryList(items=[_to_read(row) for row in rows])


@router.post("", response_model=MemoryRead, status_code=201)
async def create_memory(
    payload: MemoryCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> MemoryRead:
    row = await user_memory.create_memory(
        session,
        user,
        content=payload.content,
        kind=payload.kind,
        project_id=payload.project_id,
        source="manual",
        max_items=settings.memory_max_items,
    )
    return _to_read(row)


@router.patch("/{memory_id}", response_model=MemoryRead)
async def update_memory(
    memory_id: uuid.UUID,
    payload: MemoryUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MemoryRead:
    if payload.content is None and payload.kind is None:
        raise ValidationError("нечего обновлять")
    row = await user_memory.update_memory(
        session,
        user.id,
        memory_id,
        content=payload.content,
        kind=payload.kind,
    )
    return _to_read(row)


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await user_memory.delete_memory(session, user.id, memory_id)
