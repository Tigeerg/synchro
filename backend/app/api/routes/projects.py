from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.catalog.loader import load_agents, load_presets
from app.core.config import Settings
from app.models.user import User
from app.schemas.project_usage import ProjectUsage
from app.schemas.projects import (
    AgentList,
    PresetList,
    ProjectCreate,
    ProjectDetail,
    ProjectList,
    ProjectUpdate,
    ToolPermissionRead,
    ToolPermissionSet,
)
from app.services import agent_permissions
from app.services.errors import NotFoundError, ValidationError
from app.services.project_usage import get_project_usage
from app.services.projects import (
    agent_to_read,
    create_project,
    delete_project,
    get_owned_project,
    get_project_detail,
    list_projects,
    preset_to_read,
    update_project,
)
from app.services.user_preset_access import allowed_preset_keys

router = APIRouter(tags=["projects"])


@router.get("/presets", response_model=PresetList)
async def get_presets(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> PresetList:
    allowed = await allowed_preset_keys(session, user)
    presets = load_presets()
    if allowed is not None:
        presets = tuple(preset for preset in presets if preset.key in allowed)
    return PresetList(items=[preset_to_read(preset) for preset in presets])


@router.get("/agents", response_model=AgentList)
async def get_agents(user: User = Depends(get_current_user)) -> AgentList:
    return AgentList(items=[agent_to_read(agent) for agent in load_agents()])


@router.get("/projects", response_model=ProjectList)
async def get_projects(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProjectList:
    return ProjectList(items=await list_projects(session, user))


@router.post("/projects", response_model=ProjectDetail, status_code=201)
async def post_project(
    payload: ProjectCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProjectDetail:
    return await create_project(session, user, payload, settings)


@router.get("/projects/{project_id}", response_model=ProjectDetail)
async def get_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProjectDetail:
    return await get_project_detail(session, user, project_id)


@router.get("/projects/{project_id}/usage", response_model=ProjectUsage)
async def get_project_usage_route(
    project_id: uuid.UUID,
    days: int = Query(30, ge=0, le=365),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProjectUsage:
    return await get_project_usage(session, user, project_id, days)


@router.patch("/projects/{project_id}", response_model=ProjectDetail)
async def patch_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProjectDetail:
    return await update_project(session, user, project_id, payload, settings)


@router.delete("/projects/{project_id}", status_code=204)
async def remove_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    await delete_project(session, user, project_id, settings)


class GitCommitRequest(BaseModel):
    message: str = Field(min_length=1, max_length=200)


class GitRemoteRequest(BaseModel):
    url: str = Field(min_length=10, max_length=500)
    token: str = Field(min_length=1, max_length=500)


class GitPushRequest(BaseModel):
    message: str = Field(default="synchro sync", min_length=1, max_length=200)


@router.get("/projects/{project_id}/git/status")
async def project_git_status(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Git status of the project's content mirror (hub versioning, step A)."""
    from app.services.project_git import project_git_status as _status
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return await _status(session, settings, project)


@router.get("/projects/{project_id}/git/log")
async def project_git_log(
    project_id: uuid.UUID,
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Recent commits of the project's content mirror."""
    from app.services.project_git import project_git_log as _log
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return {"items": await _log(session, settings, project, limit)}


@router.post("/projects/{project_id}/git/commit")
async def project_git_commit(
    project_id: uuid.UUID,
    payload: GitCommitRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Materialise the project tree and commit it to its git mirror."""
    from app.services.project_git import project_git_commit as _commit
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return await _commit(session, settings, project, payload.message)


@router.get("/projects/{project_id}/git/remote")
async def project_git_remote(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Whether a GitHub storage remote is connected (never returns the token)."""
    from app.services.project_git import remote_info
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return remote_info(project)


@router.put("/projects/{project_id}/git/remote")
async def connect_project_git_remote(
    project_id: uuid.UUID,
    payload: GitRemoteRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Connect an optional GitHub remote (token stored encrypted)."""
    from app.services.project_git import connect_remote
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return await connect_remote(session, settings, project, payload.url, payload.token)


@router.delete("/projects/{project_id}/git/remote")
async def disconnect_project_git_remote(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Disconnect the GitHub remote and forget its token."""
    from app.services.project_git import disconnect_remote
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return await disconnect_remote(session, project)


@router.post("/projects/{project_id}/git/push")
async def push_project_git(
    project_id: uuid.UUID,
    payload: GitPushRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Commit the project mirror and push it to the connected GitHub remote."""
    from app.services.project_git import project_git_push
    from app.services.projects import get_owned_project

    project = await get_owned_project(session, user, project_id)
    return await project_git_push(session, settings, project, payload.message)


@router.get("/projects/{project_id}/permissions", response_model=list[ToolPermissionRead])
async def list_project_permissions(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ToolPermissionRead]:
    project = await get_owned_project(session, user, project_id)
    rows = await agent_permissions.list_permissions(session, project.id)
    return [
        ToolPermissionRead(
            id=row.id,
            skill_key=row.skill_key,
            resource_pattern=row.resource_pattern,
            decision=row.decision,
            created_at=row.created_at,
            revoked_at=row.revoked_at,
        )
        for row in rows
    ]


@router.put("/projects/{project_id}/permissions", response_model=ToolPermissionRead)
async def set_project_permission(
    project_id: uuid.UUID,
    payload: ToolPermissionSet,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ToolPermissionRead:
    project = await get_owned_project(session, user, project_id)
    row = await agent_permissions.set_permission(
        session,
        user,
        project.id,
        skill_key=payload.skill_key,
        resource_pattern=payload.resource_pattern,
        decision=payload.decision,
    )
    return ToolPermissionRead(
        id=row.id,
        skill_key=row.skill_key,
        resource_pattern=row.resource_pattern,
        decision=row.decision,
        created_at=row.created_at,
        revoked_at=row.revoked_at,
    )


class ProjectHooksPayload(BaseModel):
    hooks: list[dict[str, Any]] = Field(default_factory=list)


class ProjectHooksRead(BaseModel):
    hooks: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


@router.get("/projects/{project_id}/hooks", response_model=ProjectHooksRead)
async def get_project_hooks(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProjectHooksRead:
    """Read the project's .synchro/hooks.json (empty when not configured)."""
    from app.services.agent_hooks import hooks_to_payload, read_project_hooks

    project = await get_owned_project(session, user, project_id)
    config = await read_project_hooks(session, project, settings)
    return ProjectHooksRead(
        hooks=list(hooks_to_payload(config)["hooks"]),
        error=config.error,
    )


@router.put("/projects/{project_id}/hooks", response_model=ProjectHooksRead)
async def put_project_hooks(
    project_id: uuid.UUID,
    payload: ProjectHooksPayload,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProjectHooksRead:
    """Validate and store hooks as .synchro/hooks.json (a new file version)."""
    from app.services.agent_hooks import HookConfigError, hooks_to_payload, save_project_hooks

    project = await get_owned_project(session, user, project_id)
    try:
        config = await save_project_hooks(session, user, project, payload.model_dump(), settings)
    except HookConfigError as exc:
        raise ValidationError(str(exc)) from exc
    return ProjectHooksRead(hooks=list(hooks_to_payload(config)["hooks"]))


@router.delete("/projects/{project_id}/permissions", status_code=204)
async def revoke_project_permission(
    project_id: uuid.UUID,
    skill_key: str = Query(min_length=1, max_length=64),
    resource_pattern: str = Query(default="", max_length=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    project = await get_owned_project(session, user, project_id)
    revoked = await agent_permissions.revoke_permission(
        session, project.id, skill_key=skill_key, resource_pattern=resource_pattern
    )
    if not revoked:
        raise NotFoundError("permission not found")
