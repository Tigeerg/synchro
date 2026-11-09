from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_preset
from app.core.config import Settings, get_settings
from app.models.chat import Conversation
from app.models.user import User


class SkillError(ValueError):
    """A skill received unknown or invalid arguments; safe to show to the model."""


@dataclass(frozen=True)
class SkillContext:
    session: AsyncSession
    user: User
    conversation: Conversation
    # Provider/global settings used to validate model changes. Optional so direct
    # handler calls (tests) can omit it; chat.py always passes it.
    settings: Settings | None = None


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


def _bool_arg(arguments: dict[str, Any], name: str, *, required: bool = False) -> bool | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, bool):
        raise SkillError(f"argument '{name}' must be a boolean")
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


async def web_search(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily to keep the service graph acyclic, like other handlers.
    from app.services.web_search import WebSearchError, run_web_search

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True)
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=10)
    settings = context.settings or get_settings()
    try:
        results = await run_web_search(settings, query or "", limit)
    except WebSearchError as exc:
        raise SkillError(str(exc)) from exc
    return SkillResult(summary=f"найдено {len(results)}", payload={"items": results})


# --- chat management (Step 2.2 §2.1, always-on) -------------------------------


async def get_chat_settings(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    conversation = context.conversation
    payload = {
        "title": conversation.title,
        "model": conversation.model,
        "preset_key": conversation.preset_key,
        "agent_key": conversation.agent_key,
        "project_id": str(conversation.project_id) if conversation.project_id else None,
        "mode": conversation.mode,
        "pinned": conversation.pinned,
        "archived": conversation.archived,
    }
    return SkillResult(summary=f"чат: {conversation.title}", payload=payload)


async def rename_chat(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if len(title) > 200:
        raise SkillError("title must be at most 200 characters")
    context.conversation.title = title
    await context.session.commit()
    return SkillResult(summary=f"заголовок чата: {title}", payload={"title": title})


async def set_chat_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    key = _string_arg(data, "preset_key", required=True)
    if get_preset(key) is None:
        raise SkillError(f"unknown preset key: {key}")
    context.conversation.preset_key = key
    await context.session.commit()
    return SkillResult(summary=f"пресет чата: {key}", payload={"preset_key": key})


async def set_chat_model(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily: app.services.* transitively imports chat, which imports
    # this module, so module-level imports here would create a cycle.
    from app.services.conversations import validate_model
    from app.services.provider_resolution import resolve_conversation_profile

    data = _as_object(arguments)
    model = _string_arg(data, "model", required=True)
    settings = context.settings or get_settings()
    profile = await resolve_conversation_profile(context.session, context.conversation)
    allowed = list(profile.models) if profile is not None else None
    try:
        validate_model(settings, model, allowed)
    except Exception as exc:
        raise SkillError(str(exc)) from exc
    if context.conversation.model != model:
        context.conversation.model = model
        await context.session.commit()
    return SkillResult(summary=f"модель чата: {model}", payload={"model": model})


async def set_chat_pinned(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    pinned = _bool_arg(data, "pinned", required=True)
    context.conversation.pinned = pinned
    await context.session.commit()
    return SkillResult(
        summary="чат закреплён" if pinned else "чат откреплён",
        payload={"pinned": pinned},
    )


async def set_chat_archived(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    archived = _bool_arg(data, "archived", required=True)
    context.conversation.archived = archived
    await context.session.commit()
    return SkillResult(
        summary="чат архивирован" if archived else "чат разархивирован",
        payload={"archived": archived},
    )


async def list_presets(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily to mirror the other catalog-aware handlers.
    from app.catalog.loader import load_presets

    _as_object(arguments)
    items = [
        {"key": preset.key, "name": preset.name, "description": preset.description}
        for preset in load_presets()
    ]
    return SkillResult(summary=f"пресетов: {len(items)}", payload={"items": items})


async def list_models(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services.provider_resolution import resolve_conversation_profile

    _as_object(arguments)
    settings = context.settings or get_settings()
    profile = await resolve_conversation_profile(context.session, context.conversation)
    models = list(profile.models) if profile is not None else list(settings.model_list)
    return SkillResult(
        summary=f"моделей: {len(models)}",
        payload={"models": models, "current": context.conversation.model},
    )


HANDLERS: dict[str, SkillHandler] = {
    "search_history": search_history,
    "list_project_chats": list_project_chats,
    "get_current_time": get_current_time,
    "web_search": web_search,
    "get_chat_settings": get_chat_settings,
    "rename_chat": rename_chat,
    "set_chat_preset": set_chat_preset,
    "set_chat_model": set_chat_model,
    "set_chat_pinned": set_chat_pinned,
    "set_chat_archived": set_chat_archived,
    "list_presets": list_presets,
    "list_models": list_models,
}


def get_handler(key: str) -> SkillHandler | None:
    return HANDLERS.get(key)
