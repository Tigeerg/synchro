from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.project_workspace import (
    MaterialContextRead,
    MaterialKindUpdate,
    MaterialRead,
    MaterialsRead,
    OverviewRead,
    RequestChanges,
    SuggestionAccept,
    SuggestionCreate,
    SuggestionRead,
    TeamCardRead,
    TeamCardUpdate,
    TeamRead,
    WorkItemCancelRead,
    WorkItemCreate,
    WorkItemDetail,
    WorkItemRead,
    WorkItemRunRead,
    WorkItemUpdate,
    WorkspaceConfig,
)
from app.services import project_workspace as ws
from app.services.errors import NotFoundError
from app.services.projects import get_owned_project

router = APIRouter(prefix="", tags=["project-workspace"])


def _require_enabled(settings: Settings) -> None:
    if not ws.enabled(settings):
        raise NotFoundError("project workspace is disabled")


@router.get("/projects/{project_id}/workspace", response_model=WorkspaceConfig)
async def get_workspace_config(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkspaceConfig:
    # Always 200: the client uses it to show or hide the workspace tabs.
    await get_owned_project(session, user, project_id)
    return WorkspaceConfig(enabled=ws.enabled(settings))


@router.get("/projects/{project_id}/workspace/overview", response_model=OverviewRead)
async def get_overview(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> OverviewRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.overview(session, project)


@router.get("/projects/{project_id}/work-items", response_model=list[WorkItemRead])
async def list_work_items(
    project_id: uuid.UUID,
    status: Annotated[str | None, Query()] = None,
    hold: Annotated[str | None, Query()] = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> list[WorkItemRead]:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.list_work_items(session, project, status=status, hold=hold)


@router.post("/projects/{project_id}/work-items", response_model=WorkItemRead, status_code=201)
async def create_work_item(
    project_id: uuid.UUID,
    payload: WorkItemCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.create_work_item(session, user, project, payload)


@router.get("/projects/{project_id}/work-items/{item_id}", response_model=WorkItemDetail)
async def get_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemDetail:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.get_item_detail(session, project, item_id)


@router.patch("/projects/{project_id}/work-items/{item_id}", response_model=WorkItemRead)
async def update_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: WorkItemUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.update_work_item(session, user, project, item_id, payload)


@router.delete("/projects/{project_id}/work-items/{item_id}", status_code=204)
async def delete_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    await ws.delete_work_item(session, project, item_id)


@router.post("/projects/{project_id}/work-items/{item_id}/accept", response_model=WorkItemRead)
async def accept_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.accept_work_item(session, user, project, item_id)


@router.post(
    "/projects/{project_id}/work-items/{item_id}/request-changes",
    response_model=WorkItemRead,
)
async def request_changes(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: RequestChanges,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.request_changes(
        session, user, project, item_id, payload.notes, payload.to_status
    )


@router.post(
    "/projects/{project_id}/work-items/{item_id}/run",
    response_model=WorkItemRunRead,
    status_code=202,
)
async def run_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemRunRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    item = await ws.get_owned_item(session, project, item_id)
    queue_item = await ws.start_work_item_run(session, user, project, item, settings)
    return WorkItemRunRead(
        queue_item_id=queue_item.id, run_id=queue_item.run_id, status=queue_item.status
    )


@router.post(
    "/projects/{project_id}/work-items/{item_id}/cancel",
    response_model=WorkItemCancelRead,
)
async def cancel_work_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> WorkItemCancelRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    item = await ws.get_owned_item(session, project, item_id)
    cancelled = await ws.cancel_work_item_run(session, user, project, item)
    return WorkItemCancelRead(cancelled=cancelled)


@router.get("/projects/{project_id}/team", response_model=TeamRead)
async def get_team(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TeamRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.team(session, project)


@router.put("/projects/{project_id}/workspace/team/{agent_ref}", response_model=TeamCardRead)
async def update_team_card(
    project_id: uuid.UUID,
    agent_ref: str,
    payload: TeamCardUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TeamCardRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.update_team_card(session, project, agent_ref, payload)


@router.get("/projects/{project_id}/materials", response_model=MaterialsRead)
async def get_materials(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> MaterialsRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.materials(session, project)


@router.get(
    "/projects/{project_id}/materials/{file_id}/context",
    response_model=MaterialContextRead,
)
async def get_material_context(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> MaterialContextRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    return await ws.material_context(session, project, file_id)


@router.patch("/projects/{project_id}/materials/{file_id}", response_model=MaterialRead)
async def update_material_kind(
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    payload: MaterialKindUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> MaterialRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    row = await ws.set_material_kind(session, project, file_id, payload.material_kind)
    return MaterialRead.model_validate(row)


@router.get("/projects/{project_id}/inbox", response_model=list[SuggestionRead])
async def list_inbox(
    project_id: uuid.UUID,
    status: Annotated[str | None, Query()] = "open",
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> list[SuggestionRead]:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    rows = await ws.list_suggestions(session, project, status=status)
    return [SuggestionRead.model_validate(row) for row in rows]


@router.post("/projects/{project_id}/inbox", response_model=SuggestionRead, status_code=201)
async def create_inbox_item(
    project_id: uuid.UUID,
    payload: SuggestionCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SuggestionRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    row = await ws.create_suggestion(session, user, project, payload)
    return SuggestionRead.model_validate(row)


@router.post("/projects/{project_id}/inbox/{suggestion_id}/accept", response_model=SuggestionRead)
async def accept_inbox_item(
    project_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    payload: SuggestionAccept,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SuggestionRead:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    row = await ws.accept_suggestion(session, user, project, suggestion_id, payload)
    return SuggestionRead.model_validate(row)


@router.delete("/projects/{project_id}/inbox/{suggestion_id}", status_code=204)
async def dismiss_inbox_item(
    project_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    _require_enabled(settings)
    project = await get_owned_project(session, user, project_id)
    await ws.dismiss_suggestion(session, user, project, suggestion_id)
