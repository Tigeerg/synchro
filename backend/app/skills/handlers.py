from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation
from app.models.user import User


class SkillError(ValueError):
    """A skill received unknown or invalid arguments; safe to show to the model."""


@dataclass(frozen=True)
class SkillContext:
    session: AsyncSession
    user: User
    conversation: Conversation


@dataclass(frozen=True)
class SkillResult:
    summary: str
    payload: dict[str, Any] | None = None


SkillHandler = Callable[[SkillContext, dict[str, Any]], Awaitable[SkillResult]]


def _as_object(arguments: object) -> dict[str, Any]:
    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        raise SkillError("arguments must be a JSON object")
    return arguments


def _string_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    required: bool = False,
) -> str | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, str):
        raise SkillError(f"argument '{name}' must be a string")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise SkillError(f"argument '{name}' must not be empty")
        return None
    return cleaned


def _int_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    value = arguments.get(name, default)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise SkillError(f"argument '{name}' must be an integer")
    if value < minimum or value > maximum:
        raise SkillError(f"argument '{name}' must be between {minimum} and {maximum}")
    return value


async def search_history(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily: app.services.__init__ imports chat, which imports skills,
    # so a module-level import here creates a circular import in fresh processes.
    from app.services.search import search_messages

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True)
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=20)

    response = await search_messages(
        context.session,
        context.user,
        query=query or "",
        limit=limit,
    )
    items = [
        {
            "conversation_id": str(hit.conversation_id),
            "title": hit.conversation_title,
            "snippet": hit.snippet,
            "date": hit.created_at.isoformat(),
        }
        for hit in response.items
    ]
    return SkillResult(summary=f"найдено {len(items)}", payload={"items": items})


async def list_project_chats(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    limit = _int_arg(data, "limit", default=10, minimum=1, maximum=20)

    project_id = context.conversation.project_id
    if project_id is None:
        raise SkillError("conversation does not belong to a project")

    rows = list(
        await context.session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == context.user.id,
                Conversation.project_id == project_id,
                Conversation.archived.is_(False),
            )
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
    )
    items = [
        {
            "id": str(conversation.id),
            "title": conversation.title,
            "updated_at": conversation.updated_at.isoformat(),
        }
        for conversation in rows
    ]
    return SkillResult(summary=f"найдено {len(items)}", payload={"items": items})


async def get_current_time(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    now = datetime.now(UTC)
    timestamp = now.isoformat()
    return SkillResult(
        summary=f"Текущее время: {timestamp} (UTC)",
        payload={"timestamp": timestamp, "timezone": "UTC"},
    )


HANDLERS: dict[str, SkillHandler] = {
    "search_history": search_history,
    "list_project_chats": list_project_chats,
    "get_current_time": get_current_time,
}


def get_handler(key: str) -> SkillHandler | None:
    return HANDLERS.get(key)
