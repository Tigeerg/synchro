from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.chat import Conversation, Message, MessageRole
from app.schemas.chat import ChatRequest
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage
from app.services.conversations import validate_model
from app.services.errors import PayloadTooLargeError
from app.services.memory import build_context

logger = logging.getLogger(__name__)

EventKind = Literal["meta", "delta", "done", "error"]


@dataclass(frozen=True)
class ChatEvent:
    kind: EventKind
    data: dict[str, Any]


@dataclass(frozen=True)
class PreparedChat:
    conversation_id: str
    user_message_id: str
    model: str
    title: str
    context: list[ProviderMessage]


async def prepare_chat(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    payload: ChatRequest,
) -> PreparedChat:
    if len(payload.content) > settings.max_message_chars:
        raise PayloadTooLargeError(
            f"message is longer than {settings.max_message_chars} characters"
        )
    model = validate_model(settings, payload.model or conversation.model)
    if conversation.model != model:
        conversation.model = model

    last_sequence = (
        await session.scalar(
            select(func.max(Message.sequence)).where(Message.conversation_id == conversation.id)
        )
        or 0
    )
    if last_sequence == 0 and conversation.title == "New chat":
        conversation.title = _title_from(payload.content)

    user_message = Message(
        conversation_id=conversation.id,
        sequence=last_sequence + 1,
        role=MessageRole.user,
        content=payload.content,
    )
    conversation.updated_at = datetime.now(UTC)
    session.add(user_message)
    await session.commit()
    await session.refresh(user_message)

    context = await build_context(session, conversation, settings)
    return PreparedChat(
        conversation_id=str(conversation.id),
        user_message_id=str(user_message.id),
        model=model,
        title=conversation.title,
        context=context,
    )


async def stream_reply(
    session: AsyncSession,
    provider: ChatProvider,
    conversation: Conversation,
    prepared: PreparedChat,
) -> AsyncIterator[ChatEvent]:
    yield ChatEvent(
        kind="meta",
        data={
            "conversation_id": prepared.conversation_id,
            "user_message_id": prepared.user_message_id,
            "model": prepared.model,
        },
    )

    pieces: list[str] = []
    input_tokens = 0
    output_tokens = 0
    cost_rub = 0.0
    response_model = prepared.model

    try:
        async for chunk in provider.stream(prepared.context, prepared.model):
            if chunk.model:
                response_model = chunk.model
            if chunk.text:
                pieces.append(chunk.text)
                yield ChatEvent(kind="delta", data={"text": chunk.text})
            input_tokens = max(input_tokens, chunk.input_tokens)
            output_tokens = max(output_tokens, chunk.output_tokens)
            cost_rub = max(cost_rub, chunk.cost_rub)
    except ProviderError as exc:
        logger.warning("provider failed for conversation %s: %s", conversation.id, exc)
        yield ChatEvent(
            kind="error",
            data={"code": "provider_error", "message": str(exc)},
        )
        return
    except Exception:
        logger.exception("unexpected chat failure for conversation %s", conversation.id)
        yield ChatEvent(
            kind="error",
            data={"code": "internal_error", "message": "Не удалось получить ответ"},
        )
        return

    content = "".join(pieces).strip()
    if not content:
        yield ChatEvent(
            kind="error",
            data={"code": "empty_response", "message": "Модель вернула пустой ответ"},
        )
        return

    last_sequence = (
        await session.scalar(
            select(func.max(Message.sequence)).where(Message.conversation_id == conversation.id)
        )
        or 0
    )
    assistant = Message(
        conversation_id=conversation.id,
        sequence=last_sequence + 1,
        role=MessageRole.assistant,
        content=content,
        model=response_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_rub=cost_rub,
    )
    conversation.updated_at = datetime.now(UTC)
    session.add(assistant)
    await session.commit()
    await session.refresh(assistant)

    yield ChatEvent(
        kind="done",
        data={
            "message_id": str(assistant.id),
            "model": response_model,
            "title": conversation.title,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_rub": cost_rub,
            },
        },
    )


def _title_from(content: str) -> str:
    compact = " ".join(content.split())
    if len(compact) <= 60:
        return compact
    return compact[:57].rstrip() + "..."
