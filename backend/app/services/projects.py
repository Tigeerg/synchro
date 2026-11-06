from __future__ import annotations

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
        instructions=preset.instructions,
        default_agent_keys=list(preset.default_agent_keys),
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


def project_to_read(project: Project, conversation_count: int) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        name=project.name,
        description=project.description,
        preset_key=project.preset_key,
        default_agent_key=project.default_agent_key,
        agent_keys=list(project.agent_keys),
        provider_profile_id=project.provider_profile_id,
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
        **project_to_read(project, conversation_count).model_dump(),
        preset=preset_to_read(preset),
        agents=agents,
        provider=provider,
    )


async def project_detail(session: AsyncSession, project: Project) -> ProjectDetail:
    profile = await find_profile(session, project.user_id, project.provider_profile_id)
    provider = profile_to_read(profile) if profile is not None else None
    return _detail(project, await _conversation_count(session, project.id), provider)


async def create_project(
    session: AsyncSession, user: User, payload: ProjectCreate
) -> ProjectDetail:
    preset = get_preset(payload.preset_key)
    if preset is None:
        raise ValidationError(f"unknown preset key: {payload.preset_key}")

    keys, default = _resolve_agent_keys(preset, payload.agent_keys, payload.default_agent_key)
    if payload.provider_profile_id is not None:
        profile = await get_owned_profile(session, user, payload.provider_profile_id)
        if not profile.enabled:
            raise ValidationError("provider profile is disabled")
    project = Project(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description,
        preset_key=preset.key,
        default_agent_key=default,
        agent_keys=keys,
        provider_profile_id=payload.provider_profile_id,
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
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
            .where(Project.user_id == user.id)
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
) -> ProjectDetail:
    project = await get_owned_project(session, user, project_id)
    data = payload.model_dump(exclude_unset=True)

    if data.get("name") is not None:
        project.name = data["name"].strip()
    if "description" in data:
        project.description = data["description"]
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

    preset_changed = data.get("preset_key") is not None and data["preset_key"] != project.preset_key
    preset = get_preset(project.preset_key)
    if preset_changed:
        preset = get_preset(data["preset_key"])
        if preset is None:
            raise ValidationError(f"unknown preset key: {data['preset_key']}")
        project.preset_key = preset.key
    if preset is None:
        raise RuntimeError(
            f"project {project.id} references preset '{project.preset_key}' "
            "that is missing from the catalog"
        )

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
        if default not in keys:
            preferred = preset.default_agent_keys[0]
            default = preferred if preferred in keys else keys[0]

    project.agent_keys = keys
    project.default_agent_key = default

    # A preset or role-set change must not leave existing project chats on a
    # stale prompt or on a role the project no longer offers.
    if preset_changed or data.get("agent_keys") is not None:
        conversations = list(
            await session.scalars(
                select(Conversation).where(
                    Conversation.project_id == project.id,
                    Conversation.user_id == user.id,
                )
            )
        )
        for conversation in conversations:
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
            conversation.agent_key = agent_key
            conversation.system_prompt = build_system_prompt(preset, agent)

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
