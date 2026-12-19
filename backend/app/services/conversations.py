from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.catalog.loader import build_system_prompt, get_agent, get_preset
from app.core.config import Settings
from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, Tag
from app.models.project import Project
from app.models.user import User
from app.schemas.chat import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    TagRead,
)
from app.schemas.user_presets import USER_PRESET_PREFIX
from app.services.errors import ConflictError, NotFoundError, ValidationError
from app.services.like import contains_pattern
from app.services.platform_providers import resolve_platform_provider_for_user
from app.services.projects import get_owned_project
from app.services.provider_models import _is_aitunnel, fetch_aitunnel_image_prices
from app.services.provider_profiles import find_profile
from app.services.provider_resolution import resolve_conversation_profile, resolve_project_profile
from app.services.routing import auto_model_allowed
from app.services.user_presets import resolve_conversation_user_preset

MAX_PAGE_SIZE = 100


def _message_count_subquery():
    # Count only main-thread messages (branch_id IS NULL) so the hub/project
    # card number matches the length of the main message list.
    return (
        select(func.count(Message.id))
        .where(
            Message.conversation_id == Conversation.id,
            Message.branch_id.is_(None),
        )
        .correlate(Conversation)
        .scalar_subquery()
    )


def _public_system_prompt(conversation: Conversation) -> str | None:
    """Hides the composed/base system prompt for preset and project chats.

    A preset or project chat stores the full composed prompt on the row (it is
    used to build LLM requests) and it embeds hidden base preset `instructions`
    and base role prompts. Only a plain assistant chat with no preset and no
    project carries the user's *own* prompt, so only its prompt may reach the
    client. Everything else is returned as null.
    """
    if conversation.preset_key is not None or conversation.project_id is not None:
        return None
    return conversation.system_prompt


def conversation_to_read(conversation: Conversation, message_count: int) -> ConversationRead:
    project = _conversation_project(conversation)
    return ConversationRead(
        id=conversation.id,
        title=conversation.title,
        mode=conversation.mode,
        model=conversation.model,
        system_prompt=_public_system_prompt(conversation),
        summary=conversation.summary,
        pinned=conversation.pinned,
        archived=conversation.archived,
        tags=[TagRead.model_validate(tag) for tag in conversation.tags],
        message_count=message_count,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        project_id=conversation.project_id,
        agent_key=conversation.agent_key,
        # Only standalone thematic chats persist preset_key. Project chats point
        # at a project and report NULL here; their preset is derived from it.
        preset_key=conversation.preset_key,
        project_name=project.name if project is not None else None,
        provider_profile_id=conversation.provider_profile_id,
        style=conversation.style,
        style_prompt=conversation.style_prompt,
        image_model=conversation.image_model,
        research_mode=conversation.research_mode,
        plan_mode=conversation.plan_mode,
        critic_mode=conversation.critic_mode,
        hidden=conversation.hidden,
        plan=conversation.plan,
    )


def _conversation_project(conversation: Conversation) -> Project | None:
    if "project" in sa_inspect(conversation).unloaded:
        return None
    return conversation.project


def compose_project_prompt(project: Project, agent_key: str) -> str:
    preset = get_preset(project.preset_key)
    agent = get_agent(agent_key)
    if preset is None or agent is None:
        raise RuntimeError(
            f"project {project.id} references catalog entries that are no longer available"
        )
    return build_system_prompt(preset, agent)


def validate_model(
    settings: Settings,
    model: str,
    allowed_models: list[str] | None = None,
) -> str:
    candidates = settings.model_list if allowed_models is None else allowed_models
    if model not in candidates:
        raise ConflictError(f"model is not available: {model}")
    return model


def validate_model_or_auto(
    settings: Settings,
    model: str,
    allowed_models: list[str] | None = None,
) -> str:
    """Accept ``"auto"`` only when routing can resolve a concrete strong model.

    With routing disabled it falls through to the regular model validation, so
    the caller keeps the previous error/fallback behaviour for unavailable ids.
    """
    if model == "auto" and auto_model_allowed(settings, allowed_models):
        return model
    return validate_model(settings, model, allowed_models)


async def get_owned_conversation(
    session: AsyncSession, user: User, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .options(selectinload(Conversation.tags), selectinload(Conversation.project))
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    return conversation


async def _reload_conversation(session: AsyncSession, conversation_id: uuid.UUID) -> Conversation:
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(selectinload(Conversation.tags), selectinload(Conversation.project))
        .execution_options(populate_existing=True)
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    return conversation


async def message_count(session: AsyncSession, conversation_id: uuid.UUID) -> int:
    # Only main-thread messages count toward the chat card number.
    return (
        await session.scalar(
            select(func.count(Message.id)).where(
                Message.conversation_id == conversation_id,
                Message.branch_id.is_(None),
            )
        )
        or 0
    )


async def read_conversation(session: AsyncSession, conversation: Conversation) -> ConversationRead:
    return conversation_to_read(conversation, await message_count(session, conversation.id))


async def create_conversation(
    session: AsyncSession, settings: Settings, user: User, payload: ConversationCreate
) -> ConversationRead:
    project: Project | None = None
    if payload.project_id is not None:
        project = await get_owned_project(session, user, payload.project_id)

    # Source of preset/role/prompt/model is the chat payload; a project is only
    # a grouping (a folder), so nothing is inherited from it here.
    preset_key: str | None = None
    agent_key = payload.agent_key
    system_prompt = payload.system_prompt

    if payload.preset_key is not None:
        if payload.preset_key.startswith(USER_PRESET_PREFIX):
            # A user-preset chat: the composed prompt is assembled server-side
            # from the user's own preset (base + override + role + skills), and
            # the base instructions never leave the server.
            preset_key, agent_key, system_prompt = await resolve_conversation_user_preset(
                session, user, payload.preset_key, agent_key
            )
        else:
            preset = get_preset(payload.preset_key)
            if preset is None:
                raise ValidationError(f"unknown preset key: {payload.preset_key}")
            preset_key = preset.key
            if agent_key is None:
                agent_key = preset.default_agent_keys[0]
            if agent_key not in preset.default_agent_keys:
                raise ValidationError(f"agent is not available in this preset: {agent_key}")
            agent = get_agent(agent_key)
            if agent is None:
                raise ValidationError(f"unknown agent key: {agent_key}")
            # A preset chat is bound to the preset + role prompt. A client system
            # prompt is ignored so it cannot bypass the preset instructions.
            system_prompt = build_system_prompt(preset, agent)
    elif agent_key is not None:
        raise ValidationError("agent_key requires preset_key")

    # Provider: an explicit chat profile wins; otherwise inherit the project's
    # provider (infrastructure); otherwise the user default / global resolution.
    profile = None
    if payload.provider_profile_id is not None:
        profile = await find_profile(
            session, user.id, payload.provider_profile_id, enabled_only=True
        )
        if profile is None:
            raise ValidationError("provider profile is not available")
    elif project is not None:
        profile = await resolve_project_profile(session, user, project)
    if profile is None and user.default_provider_profile_id is not None:
        # Snapshot the user's default provider into the chat so the header and
        # the first request use it even if the default changes later.
        profile = await find_profile(
            session, user.id, user.default_provider_profile_id, enabled_only=True
        )

    # A managed/trial user without an own profile is served on the assigned
    # platform key (Step 2.10.2): its models become the allowed set and its
    # default the chat's default, instead of the global environment.
    platform_provider = None
    if profile is None:
        platform_provider = await resolve_platform_provider_for_user(session, user)

    default_model = (
        profile.default_model
        if profile is not None
        else (
            platform_provider.default_model
            if platform_provider is not None
            else settings.default_model
        )
    )
    allowed_models = (
        list(profile.models)
        if profile is not None
        else list(platform_provider.models)
        if platform_provider is not None
        else None
    )
    if payload.model:
        model = validate_model_or_auto(settings, payload.model, allowed_models)
    else:
        # Step 2.6.11: an account-wide text-model default wins over the provider
        # default when it is set and present in the resolved profile (or there is
        # no profile). An explicit payload.model above always wins.
        pref_default = ((user.model_preferences or {}).get("text") or {}).get("default")
        if pref_default == "auto" and auto_model_allowed(settings, allowed_models):
            model = "auto"
        elif pref_default and (profile is None or pref_default in profile.models):
            model = validate_model(settings, pref_default, allowed_models)
        else:
            model = validate_model(settings, default_model, allowed_models)

    conversation = Conversation(
        user_id=user.id,
        title=(payload.title or "New chat").strip() or "New chat",
        model=model,
        system_prompt=system_prompt,
        project_id=project.id if project is not None else None,
        agent_key=agent_key,
        preset_key=preset_key,
        provider_profile_id=profile.id if profile is not None else None,
        hidden=payload.hidden,
        # Snapshot the account's default image model so the chat carries it even
        # if the user changes their default later. NULL keeps the platform default.
        # A per-category images default (Step 2.6.11) wins over default_image_model.
        image_model=(
            ((user.model_preferences or {}).get("images") or {}).get("default")
            or user.default_image_model
        ),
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
    project_id: uuid.UUID | None = None,
    unassigned: bool = False,
    include_flow: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ConversationRead], int]:
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    offset = max(0, offset)

    conditions = [
        Conversation.user_id == user.id,
        Conversation.archived == archived,
        Conversation.hidden.is_(False),
    ]
    if not include_flow:
        # Flow is a single dedicated screen; do not duplicate it in the hub list.
        conditions.append(Conversation.mode != CONVERSATION_MODE_FLOW)
    if pinned is not None:
        conditions.append(Conversation.pinned == pinned)
    if model:
        conditions.append(Conversation.model == model)
    if tag_id:
        conditions.append(Conversation.tags.any(Tag.id == tag_id))
    if project_id is not None:
        conditions.append(Conversation.project_id == project_id)
    if unassigned:
        conditions.append(Conversation.project_id.is_(None))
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
            .options(selectinload(Conversation.tags), selectinload(Conversation.project))
            .order_by(Conversation.pinned.desc(), Conversation.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = [conversation_to_read(conversation, count) for conversation, count in rows]
    return items, total


async def _available_image_model_ids(
    settings: Settings,
    profile,
) -> set[str]:
    """Ids of image models selectable for a chat with the given provider profile.

    Mirrors the catalog built by ``GET /image-models``: the global
    ``settings.image_models`` config, the profile's discovered ``images``-category
    models, and (for AITunnel providers) every image model of the AITunnel public
    catalog. Used to validate a per-chat ``image_model`` on PATCH so a model that
    the selector offers is actually accepted (BUG-005 regression guard).
    """
    ids: set[str] = {m for m in (settings.image_models or []) if isinstance(m, str) and m.strip()}
    if profile is not None:
        # Only the owner's explicit image-model selection is acceptable — not every
        # discovered image model (e.g. OpenRouter exposes dozens that were never
        # selected). Mirrors GET /image-models after the 1.51.2 fix.
        ids.update(m for m in (profile.image_models or []) if isinstance(m, str) and m.strip())
        is_aitunnel = _is_aitunnel((profile.base_url or "").strip())
    else:
        is_aitunnel = _is_aitunnel(settings.resolved_ai_base_url)
    if is_aitunnel:
        # Best-effort and TTL-cached; a failure here must not block the update.
        try:
            ids.update((await fetch_aitunnel_image_prices()).keys())
        except Exception:  # pragma: no cover - defensive
            pass
    return ids


async def update_conversation(
    session: AsyncSession,
    settings: Settings,
    user: User,
    conversation: Conversation,
    payload: ConversationUpdate,
    *,
    chat_files_strategy: str = "root",
    chat_file_map: dict[str, str] | None = None,
) -> ConversationRead:
    data = payload.model_dump(exclude_unset=True)
    # The files policy is not a conversation column: take it out before setattr.
    payload_files_strategy = data.pop("chat_files", None)
    payload_file_map = data.pop("chat_file_map", None)
    if payload_files_strategy is not None:
        chat_files_strategy = payload_files_strategy
    if payload_file_map is not None:
        chat_file_map = payload_file_map
    project_changed = "project_id" in data
    # Entering or leaving a project re-derives the provider, so an explicit
    # provider in the same request is ignored rather than conflicting.
    if project_changed:
        data.pop("provider_profile_id", None)
    provider_changed = "provider_profile_id" in data
    new_project: Project | None = None
    new_profile = None
    if project_changed:
        target_project_id = data.pop("project_id")
        if target_project_id is None:
            # Detaching returns the chat to the standard prompt and the global
            # provider. Project-only role and preset bindings are dropped.
            data["project_id"] = None
            data["agent_key"] = None
            data["preset_key"] = None
            data["system_prompt"] = None
            data["provider_profile_id"] = None
        else:
            if conversation.mode == CONVERSATION_MODE_FLOW:
                raise ConflictError("Flow chat cannot be moved to a project")
            new_project = await get_owned_project(session, user, target_project_id)
            if new_project.is_system:
                raise ValidationError("нельзя перенести чат в служебный проект")
            new_profile = await resolve_project_profile(session, user, new_project)
            data["project_id"] = new_project.id
            data["preset_key"] = None
            data["provider_profile_id"] = new_profile.id if new_profile is not None else None
            if new_project.preset_key is None:
                # A folder project has no roles; the chat stays a plain assistant.
                data["agent_key"] = None
                data["system_prompt"] = None
            else:
                requested_agent = data.get("agent_key")
                agent_key = requested_agent or conversation.agent_key
                if not agent_key or agent_key not in new_project.agent_keys:
                    agent_key = new_project.default_agent_key
                data["agent_key"] = agent_key
                data["system_prompt"] = compose_project_prompt(new_project, agent_key)
                if "model" not in data:
                    role_model = dict(new_project.agent_models or {}).get(agent_key)
                    if role_model is not None:
                        data["model"] = role_model
                    elif new_profile is not None and conversation.model not in new_profile.models:
                        if conversation.model != "auto" or not auto_model_allowed(
                            settings,
                            list(new_profile.models),
                        ):
                            data["model"] = new_profile.default_model

    if provider_changed:
        if conversation.project_id is not None:
            raise ValidationError("provider cannot be changed for a project chat")
        target_profile_id = data["provider_profile_id"]
        if target_profile_id is None:
            # Clearing the selection returns the chat to the global provider.
            data["provider_profile_id"] = None
            new_profile = None
        else:
            new_profile = await find_profile(session, user.id, target_profile_id, enabled_only=True)
            if new_profile is None:
                raise ValidationError("provider profile is not available")
            data["provider_profile_id"] = new_profile.id
            if "model" not in data:
                if conversation.model == "auto":
                    if not auto_model_allowed(settings, list(new_profile.models)):
                        data["model"] = new_profile.default_model
                elif conversation.model not in new_profile.models:
                    data["model"] = new_profile.default_model

    # Changing the preset of a standalone thematic chat: validate the key, re-pick
    # the default role and recompose the system prompt server-side. Project chats
    # derive their preset from the project and reject this field.
    preset_changed = False
    if not project_changed and "preset_key" in data:
        if conversation.project_id is not None:
            raise ValidationError(
                "preset cannot be changed for a project chat; it is derived from the project"
            )
        preset_changed = True
        target_preset = data.pop("preset_key")
        if target_preset is None:
            # Clear the preset/role and return the chat to a plain assistant.
            data["preset_key"] = None
            data["agent_key"] = None
            data["system_prompt"] = None
        elif target_preset.startswith(USER_PRESET_PREFIX):
            stored_key, resolved_agent, prompt = await resolve_conversation_user_preset(
                session, user, target_preset, None
            )
            data["preset_key"] = stored_key
            data["agent_key"] = resolved_agent
            data["system_prompt"] = prompt
        else:
            preset = get_preset(target_preset)
            if preset is None:
                raise ValidationError(f"unknown preset key: {target_preset}")
            data["preset_key"] = preset.key
            if preset.default_agent_keys:
                agent_key = preset.default_agent_keys[0]
                agent = get_agent(agent_key)
                if agent is None:
                    raise ValidationError(f"unknown agent key: {agent_key}")
                data["agent_key"] = agent_key
                data["system_prompt"] = build_system_prompt(preset, agent)
            else:
                # A preset without roles behaves as a plain assistant.
                data["agent_key"] = None
                data["system_prompt"] = None

    if "model" in data and data["model"] is not None:
        if project_changed or provider_changed:
            allowed_models = list(new_profile.models) if new_profile is not None else None
            if allowed_models is None:
                platform_provider = await resolve_platform_provider_for_user(session, user)
                if platform_provider is not None:
                    allowed_models = list(platform_provider.models)
        else:
            profile = await resolve_conversation_profile(session, conversation)
            if profile is not None:
                allowed_models = list(profile.models)
            else:
                platform_provider = await resolve_platform_provider_for_user(session, user)
                allowed_models = (
                    list(platform_provider.models) if platform_provider is not None else None
                )
        data["model"] = validate_model_or_auto(settings, data["model"], allowed_models)
    if "image_model" in data and data["image_model"] is not None:
        # The per-chat image model must come from the catalog the selector offers
        # for this chat: the global config, the profile's discovered image models,
        # and (for AITunnel) the public catalog. Not just settings.image_models.
        if provider_changed or project_changed:
            image_profile = new_profile
        else:
            image_profile = await resolve_conversation_profile(session, conversation)
        allowed_image_models = await _available_image_model_ids(settings, image_profile)
        if data["image_model"] not in allowed_image_models:
            raise ConflictError(f"image model is not available: {data['image_model']}")
    if (
        not project_changed
        and not preset_changed
        and "agent_key" in data
        and data["agent_key"] is None
    ):
        data.pop("agent_key")
    if not project_changed and conversation.project_id is not None:
        # Project chats are bound to the preset + role prompt; ignore attempts
        # to override it through the generic conversation API.
        data.pop("system_prompt", None)
    elif not project_changed and not preset_changed and conversation.preset_key is not None:
        # Thematic chats are bound to their preset + role prompt; a client
        # system_prompt is ignored. Changing the preset re-composes the prompt
        # server-side instead.
        data.pop("system_prompt", None)
    if not project_changed and not preset_changed and data.get("agent_key") is not None:
        agent_key = data["agent_key"].strip()
        if conversation.project_id is not None:
            project = _conversation_project(conversation)
            if project is None:
                raise NotFoundError("project not found")
            if agent_key not in project.agent_keys:
                raise ValidationError(f"agent is not available in this project: {agent_key}")
            # Switching roles also re-derives the chat model from the project's
            # per-role override (or the project provider/global default) unless
            # the caller pinned a model explicitly.
            model_override = None
            if "model" not in data and agent_key != conversation.agent_key:
                role_model = dict(project.agent_models or {}).get(agent_key)
                project_profile = await resolve_project_profile(session, user, project)
                allowed = list(project_profile.models) if project_profile is not None else None
                project_default = (
                    project_profile.default_model
                    if project_profile is not None
                    else settings.default_model
                )
                model_override = validate_model_or_auto(
                    settings,
                    role_model or project_default,
                    allowed,
                )
            data["agent_key"] = agent_key
            data["system_prompt"] = compose_project_prompt(project, agent_key)
            if model_override is not None:
                data["model"] = model_override
        elif conversation.preset_key is not None:
            if conversation.preset_key.startswith(USER_PRESET_PREFIX):
                stored_key, resolved_agent, prompt = await resolve_conversation_user_preset(
                    session, user, conversation.preset_key, agent_key
                )
                data["agent_key"] = resolved_agent
                data["system_prompt"] = prompt
            else:
                preset = get_preset(conversation.preset_key)
                if preset is None:
                    raise RuntimeError(
                        f"conversation {conversation.id} references preset "
                        f"'{conversation.preset_key}' that is missing from the catalog"
                    )
                if agent_key not in preset.default_agent_keys:
                    raise ValidationError(f"agent is not available in this preset: {agent_key}")
                agent = get_agent(agent_key)
                if agent is None:
                    raise ValidationError(f"unknown agent key: {agent_key}")
                data["agent_key"] = agent_key
                data["system_prompt"] = build_system_prompt(preset, agent)
        else:
            raise ValidationError("agent_key requires a project or preset")
    # Migrate files before touching conversation fields: a path-plan error must
    # leave both the chat and the project exactly as they were.
    if project_changed and new_project is not None:
        await _migrate_chat_files_to_project(
            session,
            settings,
            user,
            conversation,
            new_project,
            strategy=chat_files_strategy,
            mapping=chat_file_map,
        )
    for field, value in data.items():
        setattr(conversation, field, value)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()
    loaded = await _reload_conversation(session, conversation.id)
    return await read_conversation(session, loaded)


async def _chat_attachment_rows(
    session: AsyncSession, conversation: Conversation
) -> list[tuple[Any, Project]]:
    """``(file, project)`` rows attached to the chat, in stable order."""
    from app.models.attachment import ConversationAttachment
    from app.models.workspace import WorkspaceFile

    return (
        await session.execute(
            select(WorkspaceFile, Project)
            .join(ConversationAttachment, ConversationAttachment.file_id == WorkspaceFile.id)
            .join(Project, Project.id == WorkspaceFile.project_id)
            .where(ConversationAttachment.conversation_id == conversation.id)
            .order_by(WorkspaceFile.path)
        )
    ).all()


async def pending_chat_files(session: AsyncSession, conversation: Conversation) -> list[str]:
    """Relative paths of this chat's files that a project attach would move."""
    rows = await _chat_attachment_rows(session, conversation)
    seen: set[uuid.UUID] = set()
    result: list[str] = []
    for row, project in rows:
        if not project.is_system or row.file_group_id in seen:
            continue
        seen.add(row.file_group_id)
        result.append(_chat_rel_path(conversation, row.path, row.name))
    return result


def _chat_rel_path(conversation: Conversation, path: str, fallback_name: str) -> str:
    prefix = f"chat-{conversation.id}/"
    return path[len(prefix) :] if path.startswith(prefix) else fallback_name


def _chat_folder_name(conversation: Conversation) -> str:
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", conversation.title or "")
    base = re.sub(r"\s+", " ", base).strip()[:60].strip(" .")
    return base or f"chat-{str(conversation.id)[:8]}"


def _unique_folder_name(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    index = 2
    while f"{name} ({index})" in taken:
        index += 1
    return f"{name} ({index})"


def _blocked_path(candidate: str, taken: set[str]) -> str | None:
    """Why ``candidate`` is unusable: ``taken`` (same path, or a folder that
    holds files), ``ancestor_file`` (a parent path is a file) or ``None``."""
    if candidate in taken:
        return "taken"
    parts = candidate.split("/")
    for index in range(1, len(parts)):
        if "/".join(parts[:index]) in taken:
            return "ancestor_file"
    prefix = candidate + "/"
    if any(path.startswith(prefix) for path in taken):
        return "taken"
    return None


def _free_migration_path(candidate: str, taken: set[str]) -> str:
    """Rename the file part until it no longer collides with a file or folder."""
    if _blocked_path(candidate, taken) is None:
        return candidate
    parts = candidate.split("/")
    if any("/".join(parts[:index]) in taken for index in range(1, len(parts))):
        raise ValidationError(f"путь занят файлом: {candidate}")
    head, sep, tail = candidate.rpartition("/")
    name, dot, ext = tail.partition(".")
    index = 2
    while True:
        if not name and dot:
            new_tail = f"{dot}{ext} ({index})"
        elif dot:
            new_tail = f"{name} ({index}){dot}{ext}"
        else:
            new_tail = f"{name} ({index})"
        proposal = f"{head}{sep}{new_tail}"
        if _blocked_path(proposal, taken) is None:
            return proposal
        index += 1


async def _migrate_chat_files_to_project(
    session: AsyncSession,
    settings: Settings,
    user: User,
    conversation,
    new_project,
    *,
    strategy: str = "root",
    mapping: dict[str, str] | None = None,
) -> None:
    """Move a projectless chat's files into the target project on attach.

    The project becomes the shared store for all its chats. ``strategy`` decides
    where the files land: ``root`` (strip the per-chat namespace), ``chat_folder``
    (keep them together in a folder named after the chat) or ``sort`` (a file ->
    project-folder mapping chosen by the user). Paths stay unique inside the
    project.
    """
    from starlette.concurrency import run_in_threadpool

    from app.models.workspace import WorkspaceFile
    from app.services.workspace import (  # noqa: PLC2701 - internal path helper
        MAX_PATH_LENGTH,
        _file_path,
        current_version_condition,
        normalize_folder_value,
    )

    if strategy not in ("root", "chat_folder", "sort"):
        raise ValidationError(f"unknown chat files strategy: {strategy}")
    rows = await _chat_attachment_rows(session, conversation)
    system_files: list[tuple[Any, Any]] = []
    seen_groups: set[uuid.UUID] = set()
    for row, project in rows:
        if not project.is_system or row.file_group_id in seen_groups:
            continue
        seen_groups.add(row.file_group_id)
        system_files.append((row, project))
    if not system_files:
        return
    taken = set(
        (
            await session.scalars(
                select(WorkspaceFile.path).where(
                    WorkspaceFile.project_id == new_project.id,
                    current_version_condition(),
                )
            )
        ).all()
    )
    folder_name = _chat_folder_name(conversation)
    if strategy == "chat_folder":
        # A folder must not collide with an existing folder *or* a root file.
        top_level = {path.split("/", 1)[0] for path in taken}
        folder_name = _unique_folder_name(folder_name, top_level)
    folders = mapping or {}
    if strategy == "sort":
        if not folders:
            raise ValidationError("chat_file_map is required for sort")
        folders = {key: normalize_folder_value(value) for key, value in folders.items()}
        rels = [_chat_rel_path(conversation, row.path, row.name) for row, _ in system_files]
        missing = [
            rel for rel in rels if rel not in folders and rel.rsplit("/", 1)[-1] not in folders
        ]
        if missing:
            raise ValidationError("chat_file_map does not cover every chat file")
        available = {
            "/".join(path.split("/")[:index])
            for path in taken
            for index in range(1, len(path.split("/")))
        }
        unknown = sorted({value for value in folders.values() if value and value not in available})
        if unknown:
            raise ValidationError(f"unknown project folder: {', '.join(unknown)}")

    # Plan every target before moving any file: a path error must not leave the
    # project half-migrated.
    plan: list[tuple[Any, Any, str]] = []
    reserved = set(taken)
    for file_row, old_project in system_files:
        rel = _chat_rel_path(conversation, file_row.path, file_row.name)
        if strategy == "chat_folder":
            rel = f"{folder_name}/{rel}"
        elif strategy == "sort":
            target_folder = folders.get(rel, folders.get(file_row.name, ""))
            rel = f"{target_folder}/{file_row.name}" if target_folder else file_row.name
        candidate = _free_migration_path(rel, reserved)
        if len(candidate) > MAX_PATH_LENGTH:
            raise ValidationError("a chat file path is too long for the project")
        reserved.add(candidate)
        plan.append((file_row, old_project, candidate))

    for file_row, old_project, candidate in plan:
        group_rows = list(
            await session.scalars(
                select(WorkspaceFile).where(
                    WorkspaceFile.file_group_id == file_row.file_group_id,
                    WorkspaceFile.user_id == user.id,
                    WorkspaceFile.project_id == old_project.id,
                )
            )
        )
        if not group_rows:
            group_rows = [file_row]
        new_name = candidate.rsplit("/", 1)[-1]
        for version_row in group_rows:
            old_disk = _file_path(settings, user.id, old_project.id, version_row.id)
            new_disk = _file_path(settings, user.id, new_project.id, version_row.id)

            def _move(src, dst) -> None:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.exists():
                    src.replace(dst)

            await run_in_threadpool(_move, old_disk, new_disk)
            version_row.project_id = new_project.id
            version_row.storage_key = f"{user.id}/{new_project.id}/{version_row.id}"
            version_row.path = candidate
            version_row.name = new_name


async def delete_conversation(session: AsyncSession, conversation: Conversation) -> None:
    """Delete a chat and the files its skills generated into the shared store.

    Files attached to the chat that live in the hidden system "Вложения" project
    would otherwise accumulate as orphans (and keep bumping file-name numbering
    for other chats), so they are removed from disk and DB here. Project files
    (a chat that belongs to a real project) are left in place.
    """
    from sqlalchemy import select as _select
    from starlette.concurrency import run_in_threadpool

    from app.core.config import get_settings
    from app.models.attachment import ConversationAttachment
    from app.models.project import Project
    from app.models.workspace import WorkspaceFile
    from app.services.workspace import _file_path  # noqa: PLC2701 - internal path helper

    settings = get_settings()
    conversation_id = conversation.id
    rows = (
        await session.execute(
            _select(WorkspaceFile, Project)
            .join(ConversationAttachment, ConversationAttachment.file_id == WorkspaceFile.id)
            .join(Project, Project.id == WorkspaceFile.project_id)
            .where(ConversationAttachment.conversation_id == conversation.id)
        )
    ).all()
    system_groups: dict[tuple[uuid.UUID, uuid.UUID], uuid.UUID] = {
        (project.id, file_row.file_group_id): project.id
        for file_row, project in rows
        if project.is_system
    }
    to_remove: list[WorkspaceFile] = []
    if system_groups:
        project_ids = {project_id for project_id, _group in system_groups}
        group_ids = {group_id for _project, group_id in system_groups}
        to_remove = list(
            await session.scalars(
                _select(WorkspaceFile).where(
                    WorkspaceFile.project_id.in_(project_ids),
                    WorkspaceFile.file_group_id.in_(group_ids),
                )
            )
        )

    await session.delete(conversation)
    await session.commit()

    if to_remove:
        from sqlalchemy import delete as _delete

        from app.models.attachment import ConversationAttachment as _Attachment
        from app.services.doc_chunks import delete_file_chunks

        file_ids = [file_row.id for file_row in to_remove]
        for file_id in file_ids:
            await delete_file_chunks(session, file_id)
        await session.execute(_delete(_Attachment).where(_Attachment.file_id.in_(file_ids)))
        await session.execute(_delete(WorkspaceFile).where(WorkspaceFile.id.in_(file_ids)))
        await session.commit()
        for file_row in to_remove:
            disk_path = _file_path(settings, file_row.user_id, file_row.project_id, file_row.id)
            await run_in_threadpool(_remove_quietly, disk_path)

    # Drop the chat's sandbox scratch dir (run_python/write_file/read_file).
    from app.services.code_sandbox import cleanup_workspace

    await run_in_threadpool(cleanup_workspace, str(conversation_id), settings.sandbox_url)


def _remove_quietly(path) -> None:  # pragma: no cover - best effort
    from pathlib import Path

    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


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
