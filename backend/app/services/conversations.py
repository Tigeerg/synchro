from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.models.chat import Conversation, Message, Tag
from app.models.user import User
from app.schemas.chat import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    TagRead,
)
from app.services.errors import ConflictError, NotFoundError
from app.services.like import contains_pattern

MAX_PAGE_SIZE = 100


def _message_count_subquery():
    return (
        select(func.count(Message.id))
        .where(Message.conversation_id == Conversation.id)
        .correlate(Conversation)
        .scalar_subquery()
    )


def conversation_to_read(conversation: Conversation, message_count: int) -> ConversationRead:
    return ConversationRead(
        id=conversation.id,
        title=conversation.title,
        model=conversation.model,
        system_prompt=conversation.system_prompt,
        summary=conversation.summary,
        pinned=conversation.pinned,
        archived=conversation.archived,
        tags=[TagRead.model_validate(tag) for tag in conversation.tags],
        message_count=message_count,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


def validate_model(settings: Settings, model: str) -> str:
    if model not in settings.model_list:
        raise ConflictError(f"model is not available: {model}")
    return model


async def get_owned_conversation(
    session: AsyncSession, user: User, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .options(selectinload(Conversation.tags))
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    return conversation


async def _reload_conversation(session: AsyncSession, conversation_id: uuid.UUID) -> Conversation:
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(selectinload(Conversation.tags))
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    return conversation


async def message_count(session: AsyncSession, conversation_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        )
        or 0
    )


async def read_conversation(session: AsyncSession, conversation: Conversation) -> ConversationRead:
    return conversation_to_read(conversation, await message_count(session, conversation.id))


async def create_conversation(
    session: AsyncSession, settings: Settings, user: User, payload: ConversationCreate
) -> ConversationRead:
    model = validate_model(settings, payload.model or settings.default_model)
    conversation = Conversation(
        user_id=user.id,
        title=(payload.title or "New chat").strip() or "New chat",
        model=model,
        system_prompt=payload.system_prompt,
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    loaded = await get_owned_conversation(session, user, conversation.id)
    return conversation_to_read(loaded, 0)


async def list_conversations(
    session: AsyncSession,
    user: User,
    *,
    query: str | None = None,
    pinned: bool | None = None,
    archived: bool = False,
    tag_id: uuid.UUID | None = None,
    model: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ConversationRead], int]:
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    offset = max(0, offset)

    conditions = [Conversation.user_id == user.id, Conversation.archived == archived]
    if pinned is not None:
        conditions.append(Conversation.pinned == pinned)
    if model:
        conditions.append(Conversation.model == model)
    if tag_id:
        conditions.append(Conversation.tags.any(Tag.id == tag_id))
    cleaned_query = (query or "").strip()
    if cleaned_query:
        pattern = contains_pattern(cleaned_query)
        conditions.append(
            or_(
                Conversation.title.ilike(pattern, escape="\\"),
                Conversation.messages.any(Message.content.ilike(pattern, escape="\\")),
            )
        )

    total = await session.scalar(select(func.count(Conversation.id)).where(*conditions)) or 0
    count_subquery = _message_count_subquery()
    rows = (
        await session.execute(
            select(Conversation, count_subquery.label("message_count"))
            .where(*conditions)
            .options(selectinload(Conversation.tags))
            .order_by(Conversation.pinned.desc(), Conversation.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = [conversation_to_read(conversation, count) for conversation, count in rows]
    return items, total


async def update_conversation(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    payload: ConversationUpdate,
) -> ConversationRead:
    data = payload.model_dump(exclude_unset=True)
    if "model" in data and data["model"] is not None:
        data["model"] = validate_model(settings, data["model"])
    for field, value in data.items():
        setattr(conversation, field, value)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()
    loaded = await _reload_conversation(session, conversation.id)
    return await read_conversation(session, loaded)


async def delete_conversation(session: AsyncSession, conversation: Conversation) -> None:
    await session.delete(conversation)
    await session.commit()


async def set_summary(
    session: AsyncSession, conversation: Conversation, summary: str | None
) -> ConversationRead:
    conversation.summary = summary
    conversation.summary_through_sequence = 0
    conversation.summary_updated_at = datetime.now(UTC)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()
    loaded = await _reload_conversation(session, conversation.id)
    return await read_conversation(session, loaded)


async def attach_tag(
    session: AsyncSession, user: User, conversation: Conversation, tag_id: uuid.UUID
) -> ConversationRead:
    tag = await session.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == user.id))
    if tag is None:
        raise NotFoundError("tag not found")
    if all(item.id != tag.id for item in conversation.tags):
        conversation.tags.append(tag)
        conversation.updated_at = datetime.now(UTC)
        await session.commit()
    loaded = await _reload_conversation(session, conversation.id)
    return await read_conversation(session, loaded)


async def detach_tag(
    session: AsyncSession, conversation: Conversation, tag_id: uuid.UUID
) -> ConversationRead:
    tag = next((item for item in conversation.tags if item.id == tag_id), None)
    if tag is not None:
        conversation.tags.remove(tag)
        conversation.updated_at = datetime.now(UTC)
        await session.commit()
    loaded = await _reload_conversation(session, conversation.id)
    return await read_conversation(session, loaded)


# --- tags -----------------------------------------------------------------


async def list_tags(session: AsyncSession, user: User) -> list[TagRead]:
    tags = await session.scalars(select(Tag).where(Tag.user_id == user.id).order_by(Tag.name.asc()))
    return [TagRead.model_validate(tag) for tag in tags]


async def create_tag(session: AsyncSession, user: User, name: str, color: str) -> TagRead:
    tag = Tag(user_id=user.id, name=name, color=color)
    session.add(tag)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("tag already exists") from exc
    await session.refresh(tag)
    return TagRead.model_validate(tag)


async def update_tag(
    session: AsyncSession, user: User, tag_id: uuid.UUID, name: str | None, color: str | None
) -> TagRead:
    tag = await session.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == user.id))
    if tag is None:
        raise NotFoundError("tag not found")
    if name is not None:
        tag.name = name
    if color is not None:
        tag.color = color
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("tag already exists") from exc
    await session.refresh(tag)
    return TagRead.model_validate(tag)


async def delete_tag(session: AsyncSession, user: User, tag_id: uuid.UUID) -> None:
    tag = await session.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == user.id))
    if tag is None:
        raise NotFoundError("tag not found")
    await session.delete(tag)
    await session.commit()
