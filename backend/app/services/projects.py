from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import (
    AgentProfile,
    Preset,
    build_system_prompt,
    get_agent,
    get_preset,
    load_agents,
)
from app.core.config import Settings
from app.models.chat import Conversation
from app.models.project import Project
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.schemas.projects import (
    AgentRead,
    PresetRead,
    ProjectCreate,
    ProjectDetail,
    ProjectRead,
    ProjectUpdate,
)
from app.schemas.provider_profiles import ProviderProfileRead
from app.services.errors import NotFoundError, ValidationError
from app.services.provider_profiles import find_profile, get_owned_profile, profile_to_read


def preset_to_read(preset: Preset) -> PresetRead:
    return PresetRead(
        key=preset.key,
        name=preset.name,
        description=preset.description,
        default_agent_keys=list(preset.default_agent_keys),
        sample_tasks=list(preset.sample_tasks),
    )


def agent_to_read(agent: AgentProfile) -> AgentRead:
    return AgentRead(
        key=agent.key,
        name=agent.name,
        description=agent.description,
        model_tier=agent.model_tier,
        skills=list(agent.skills),
    )


def _dedupe(keys: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for key in keys:
        cleaned = key.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _validate_agent_keys(keys: list[str]) -> list[str]:
    known = {agent.key for agent in load_agents()}
    unknown = [key for key in keys if key not in known]
    if unknown:
        raise ValidationError(f"unknown agent key(s): {', '.join(unknown)}")
    return keys


def _resolve_agent_keys(
    preset: Preset,
    agent_keys: list[str] | None,
    default_agent_key: str | None,
) -> tuple[list[str], str]:
    if agent_keys is None:
        keys = list(preset.default_agent_keys)
    else:
        keys = _validate_agent_keys(_dedupe(agent_keys))
        if not keys:
            raise ValidationError("agent_keys must contain at least one agent")

    if default_agent_key is None:
        preferred = preset.default_agent_keys[0]
        default = preferred if preferred in keys else keys[0]
    else:
        default = default_agent_key.strip()
        if get_agent(default) is None:
            raise ValidationError(f"unknown agent key: {default}")
        if default not in keys:
            keys.append(default)
    return keys, default


def _resolve_allowed_models(profile: ProviderProfile | None, settings: Settings) -> list[str]:
    # Without a chosen provider the project falls back to the global model list.
    return list(profile.models) if profile is not None else settings.model_list


def _validate_agent_models(
    agent_models: dict[str, str],
    agent_keys: list[str],
    allowed_models: list[str],
) -> dict[str, str]:
    """Strict validation used for explicit agent_models payloads (create/update)."""
    keys = set(agent_keys)
    allowed = set(allowed_models)
    cleaned: dict[str, str] = {}
    for key, model in agent_models.items():
        if key not in keys:
            raise ValidationError(
                f"agent_models references agent that is not in this project: {key}"
            )
        if model not in allowed:
            raise ValidationError(f"model is not available for role '{key}': {model}")
        cleaned[key] = model
    return cleaned


def _filter_agent_models(
    agent_models: dict[str, str],
    agent_keys: list[str],
    allowed_models: list[str],
) -> dict[str, str]:
    """Silently drop entries that are no longer valid after a preset/role/provider change."""
    keys = set(agent_keys)
    allowed = set(allowed_models)
    return {key: model for key, model in agent_models.items() if key in keys and model in allowed}


def project_to_read(project: Project, conversation_count: int) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        name=project.name,
        description=project.description,
        goal=project.goal,
        color=project.color,
        is_system=project.is_system,
        preset_key=project.preset_key,
        default_agent_key=project.default_agent_key,
        agent_keys=list(project.agent_keys),
        provider_profile_id=project.provider_profile_id,
        agent_models=dict(project.agent_models or {}),
        mode=project.mode,
        instructions=project.instructions,
        conversation_count=conversation_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def _conversation_count(session: AsyncSession, project_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.project_id == project_id,
                Conversation.archived.is_(False),
            )
        )
        or 0
    )


async def get_owned_project(session: AsyncSession, user: User, project_id: uuid.UUID) -> Project:
    project = await session.scalar(
        select(Project).where(Project.id == project_id, Project.user_id == user.id)
    )
    if project is None:
        raise NotFoundError("project not found")
    return project


def _detail(
    project: Project,
    conversation_count: int,
    provider: ProviderProfileRead | None,
) -> ProjectDetail:
    read = project_to_read(project, conversation_count)
    if project.preset_key is None:
        # A folder project has no preset or roles.
        return ProjectDetail(**read.model_dump(), preset=None, agents=[], provider=provider)
    preset = get_preset(project.preset_key)
    if preset is None:
        raise RuntimeError(
            f"project {project.id} references preset '{project.preset_key}' "
            "that is missing from the catalog"
        )
    agents: list[AgentRead] = []
    for key in project.agent_keys:
        agent = get_agent(key)
        if agent is None:
            raise RuntimeError(
                f"project {project.id} references agent '{key}' that is missing from the catalog"
            )
        agents.append(agent_to_read(agent))
    return ProjectDetail(
        **read.model_dump(),
        preset=preset_to_read(preset),
        agents=agents,
        provider=provider,
    )


async def project_detail(session: AsyncSession, project: Project) -> ProjectDetail:
    profile = await find_profile(session, project.user_id, project.provider_profile_id)
    provider = profile_to_read(profile) if profile is not None else None
    return _detail(project, await _conversation_count(session, project.id), provider)


# In-memory idempotency cache for create_project (single-process backend).
# Entries expire after two minutes and are pruned lazily.
_IDEMPOTENCY_TTL_SECONDS = 120.0
_IDEMPOTENCY_MAX_ENTRIES = 2048
_IDEMPOTENT_PROJECTS: dict[tuple[uuid.UUID, str], tuple[float, uuid.UUID]] = {}


async def create_project(
    session: AsyncSession, user: User, payload: ProjectCreate, settings: Settings
) -> ProjectDetail:
    # A project without a preset is a plain folder: no roles, no per-role
    # models. Agent/role payloads are rejected because they need a preset.
    if payload.preset_key is None:
        if payload.agent_keys or payload.default_agent_key or payload.agent_models:
            raise ValidationError("agent keys and per-role models require a preset")
        keys: list[str] = []
        default: str | None = None
        agent_models: dict[str, str] = {}
    else:
        preset = get_preset(payload.preset_key)
        if preset is None:
            raise ValidationError(f"unknown preset key: {payload.preset_key}")
        keys, default = _resolve_agent_keys(preset, payload.agent_keys, payload.default_agent_key)
        profile: ProviderProfile | None = None
        if payload.provider_profile_id is not None:
            profile = await get_owned_profile(session, user, payload.provider_profile_id)
            if not profile.enabled:
                raise ValidationError("provider profile is disabled")
        allowed_models = _resolve_allowed_models(profile, settings)
        agent_models = _validate_agent_models(payload.agent_models, keys, allowed_models)

    # Double-submit / Enter-key repeat protection: the client sends a stable
    # idempotency token with one create attempt; repeating the same token within
    # two minutes returns the already-created project instead of silently
    # duplicating it in the sidebar. Without a token repeated identical payloads
    # intentionally create separate projects (tests, API clients, templates).
    token = payload.idempotency_key
    now = time.monotonic()
    if token:
        cached = _IDEMPOTENT_PROJECTS.get((user.id, token))
        if cached is not None and now - cached[0] <= _IDEMPOTENCY_TTL_SECONDS:
            existing = await session.get(Project, cached[1])
            if existing is not None and existing.user_id == user.id and not existing.is_system:
                return await project_detail(session, existing)
            _IDEMPOTENT_PROJECTS.pop((user.id, token), None)
        elif cached is not None:
            _IDEMPOTENT_PROJECTS.pop((user.id, token), None)

    project = Project(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description,
        goal=payload.goal,
        color=payload.color,
        preset_key=payload.preset_key,
        default_agent_key=default,
        agent_keys=keys,
        agent_models=agent_models,
        provider_profile_id=payload.provider_profile_id,
        mode=payload.mode,
        instructions=payload.instructions,
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
    if token:
        _IDEMPOTENT_PROJECTS[(user.id, token)] = (time.monotonic(), project.id)
        if len(_IDEMPOTENT_PROJECTS) > _IDEMPOTENCY_MAX_ENTRIES:
            cutoff = time.monotonic() - _IDEMPOTENCY_TTL_SECONDS
            for key in [key for key, (stamp, _) in _IDEMPOTENT_PROJECTS.items() if stamp < cutoff]:
                _IDEMPOTENT_PROJECTS.pop(key, None)
    return await project_detail(session, project)


async def list_projects(session: AsyncSession, user: User) -> list[ProjectRead]:
    count_subquery = (
        select(func.count(Conversation.id))
        .where(Conversation.project_id == Project.id, Conversation.archived.is_(False))
        .correlate(Project)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(Project, count_subquery.label("conversation_count"))
            .where(Project.user_id == user.id, Project.is_system.is_(False))
            .order_by(Project.updated_at.desc(), Project.created_at.desc())
        )
    ).all()
    return [project_to_read(project, count) for project, count in rows]


async def get_project_detail(
    session: AsyncSession, user: User, project_id: uuid.UUID
) -> ProjectDetail:
    project = await get_owned_project(session, user, project_id)
    return await project_detail(session, project)


async def update_project(
    session: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    settings: Settings,
) -> ProjectDetail:
    project = await get_owned_project(session, user, project_id)
    data = payload.model_dump(exclude_unset=True)

    if data.get("name") is not None:
        project.name = data["name"].strip()
    if "description" in data:
        project.description = data["description"]
    if "goal" in data:
        project.goal = data["goal"]
    if "color" in data:
        project.color = data["color"]
    if "mode" in data:
        project.mode = data["mode"]
    if "instructions" in data:
        project.instructions = data["instructions"]
    if "provider_profile_id" in data:
        provider_profile_id = data["provider_profile_id"]
        if provider_profile_id is not None:
            profile = await get_owned_profile(session, user, provider_profile_id)
            # Keep an already attached disabled profile editable, but never
            # attach a different disabled one.
            if not profile.enabled and provider_profile_id != project.provider_profile_id:
                raise ValidationError("provider profile is disabled")
        # Changing the provider intentionally leaves existing conversations alone:
        # each chat keeps the profile snapshot it was created with, while new chats
        # pick up the project's current profile.
        project.provider_profile_id = provider_profile_id

    # Preset can be cleared (None) or changed to another catalog preset. A
    # project without a preset is a folder: it has no roles or per-role models.
    if "preset_key" in data:
        new_preset_key = data["preset_key"]
        if new_preset_key is None:
            preset: Preset | None = None
            preset_changed = project.preset_key is not None
            project.preset_key = None
        else:
            new_preset = get_preset(new_preset_key)
            if new_preset is None:
                raise ValidationError(f"unknown preset key: {new_preset_key}")
            preset = new_preset
            preset_changed = preset.key != project.preset_key
            project.preset_key = preset.key
    else:
        preset = get_preset(project.preset_key) if project.preset_key is not None else None
        preset_changed = False

    if preset is None:
        if data.get("agent_keys") or data.get("default_agent_key") or data.get("agent_models"):
            raise ValidationError("agent keys and per-role models require a preset")
        project.agent_keys = []
        project.default_agent_key = None
        project.agent_models = {}
        # Chats carry their own preset/role; clearing the project preset does
        # not rewrite their prompts.
    else:
        if data.get("agent_keys") is not None:
            keys = _validate_agent_keys(_dedupe(data["agent_keys"]))
            if not keys:
                raise ValidationError("agent_keys must contain at least one agent")
        elif preset_changed:
            # Switching the preset resets roles to the new preset defaults unless
            # the caller passes an explicit agent set in the same request.
            keys = list(preset.default_agent_keys)
        else:
            keys = list(project.agent_keys)
        if data.get("default_agent_key") is not None:
            default = data["default_agent_key"].strip()
            if get_agent(default) is None:
                raise ValidationError(f"unknown agent key: {default}")
            if default not in keys:
                keys.append(default)
        elif preset_changed:
            preferred = preset.default_agent_keys[0]
            default = preferred if preferred in keys else keys[0]
        else:
            default = project.default_agent_key
            if default is None or default not in keys:
                preferred = preset.default_agent_keys[0]
                default = preferred if preferred in keys else keys[0]

        project.agent_keys = keys
        project.default_agent_key = default

        # agent_models keys must stay inside agent_keys and models within the
        # chosen provider (or the global list when no provider is selected).
        provider_change = (
            data.get("agent_keys") is not None or preset_changed or "provider_profile_id" in data
        )
        if not provider_change and "agent_models" not in data:
            pass
        else:
            profile = await find_profile(session, user.id, project.provider_profile_id)
            allowed_models = _resolve_allowed_models(profile, settings)
            if "agent_models" in data:
                project.agent_models = _validate_agent_models(
                    data["agent_models"], keys, allowed_models
                )
            else:
                project.agent_models = _filter_agent_models(
                    dict(project.agent_models or {}), keys, allowed_models
                )

        # A preset or role-set change must not leave legacy project chats on a
        # stale prompt or on a role the project no longer offers. A chat that
        # binds its own preset stays untouched.
        if preset_changed or data.get("agent_keys") is not None:
            project_profile = await find_profile(session, user.id, project.provider_profile_id)
            model_allowed = _resolve_allowed_models(project_profile, settings)
            model_fallback = (
                project_profile.default_model
                if project_profile is not None
                else settings.default_model
            )
            conversations = list(
                await session.scalars(
                    select(Conversation).where(
                        Conversation.project_id == project.id,
                        Conversation.user_id == user.id,
                    )
                )
            )
            for conversation in conversations:
                if conversation.preset_key is not None:
                    continue
                current_key = conversation.agent_key
                if not preset_changed and current_key in keys:
                    continue
                agent_key = current_key if current_key in keys else default
                agent = get_agent(agent_key)
                if agent is None:
                    raise RuntimeError(
                        f"project {project.id} references agent '{agent_key}' "
                        "that is missing from the catalog"
                    )
                role_model = dict(project.agent_models or {}).get(agent_key)
                candidate = role_model or model_fallback
                conversation.agent_key = agent_key
                conversation.system_prompt = build_system_prompt(preset, agent)
                conversation.model = candidate if candidate in model_allowed else model_fallback

    project.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(project)
    return await project_detail(session, project)


async def delete_project(
    session: AsyncSession, user: User, project_id: uuid.UUID, settings: Settings
) -> None:
    project = await get_owned_project(session, user, project_id)
    await session.execute(
        update(Conversation)
        .where(Conversation.project_id == project.id, Conversation.user_id == user.id)
        .values(project_id=None, agent_key=None, system_prompt=None)
    )
    await session.delete(project)
    await session.commit()
    # Local import avoids a circular dependency: workspace.service imports
    # get_owned_project from this module. Disk cleanup is best-effort.
    from app.services.workspace import purge_project_dir

    await purge_project_dir(settings, user.id, project.id)
