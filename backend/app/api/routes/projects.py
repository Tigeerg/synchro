from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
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
)
from app.services.project_usage import get_project_usage
from app.services.projects import (
    agent_to_read,
    create_project,
    delete_project,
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
