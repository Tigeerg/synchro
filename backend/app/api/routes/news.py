from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.news import (
    NewsDigest,
    NewsFetchResult,
    NewsItemList,
    NewsItemRead,
    NewsSourceCreate,
    NewsSourceList,
    NewsSourceRead,
    NewsSourceUpdate,
)
from app.services import news as service

router = APIRouter(tags=["news"])


class NewsItemUpdate(BaseModel):
    read: bool


# --- sources ----------------------------------------------------------------


@router.get("/news/sources", response_model=NewsSourceList)
async def get_news_sources(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsSourceList:
    rows = await service.list_sources(session, user)
    return NewsSourceList(
        items=[NewsSourceRead.model_validate(row) for row in rows], total=len(rows)
    )


@router.post("/news/sources", response_model=NewsSourceRead, status_code=status.HTTP_201_CREATED)
async def post_news_source(
    payload: NewsSourceCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsSourceRead:
    return NewsSourceRead.model_validate(await service.create_source(session, user, payload))


@router.patch("/news/sources/{source_id}", response_model=NewsSourceRead)
async def patch_news_source(
    source_id: uuid.UUID,
    payload: NewsSourceUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsSourceRead:
    return NewsSourceRead.model_validate(
        await service.update_source(session, user, source_id, payload)
    )


@router.delete("/news/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_news_source(
    source_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_source(session, user, source_id)


# --- items ------------------------------------------------------------------


@router.get("/news/items", response_model=NewsItemList)
async def get_news_items(
    topic: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    source_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsItemList:
    items, total = await service.list_items(
        session,
        user,
        topic=topic,
        unread_only=unread_only,
        source_id=source_id,
        limit=limit,
        offset=offset,
    )
    return NewsItemList(items=[service.item_to_read(item) for item in items], total=total)


@router.patch("/news/items/{item_id}", response_model=NewsItemRead)
async def patch_news_item(
    item_id: uuid.UUID,
    payload: NewsItemUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsItemRead:
    item = await service.mark_read(session, user, item_id, payload.read)
    return service.item_to_read(item)


# --- digest & fetch ---------------------------------------------------------


@router.get("/news/digest", response_model=NewsDigest)
async def get_news_digest(
    topics: str | None = Query(default=None, description="comma-separated topics"),
    limit: int = Query(default=60, ge=1, le=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsDigest:
    topic_list = [part.strip() for part in topics.split(",") if part.strip()] if topics else None
    return await service.build_digest(session, user, topics=topic_list, limit=limit)


@router.post("/news/fetch", response_model=NewsFetchResult)
async def post_news_fetch(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NewsFetchResult:
    return await service.fetch_all(session, user)
