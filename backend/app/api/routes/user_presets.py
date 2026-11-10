from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.user_presets import (
    UserPresetCreate,
    UserPresetList,
    UserPresetRead,
    UserPresetUpdate,
    UserRoleCreate,
    UserRoleList,
    UserRoleRead,
    UserRoleUpdate,
)
from app.services.user_presets import (
    create_user_preset,
    create_user_role,
    delete_user_preset,
    delete_user_role,
    get_user_preset,
    list_user_presets,
    list_user_roles,
    update_user_preset,
    update_user_role,
)

router = APIRouter(tags=["user-presets"])


# --- user presets -----------------------------------------------------------


@router.get("/user-presets", response_model=UserPresetList)
async def get_user_presets(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserPresetList:
    return UserPresetList(items=await list_user_presets(session, user))


@router.post("/user-presets", response_model=UserPresetRead, status_code=201)
async def post_user_preset(
    payload: UserPresetCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserPresetRead:
    return await create_user_preset(session, user, payload)


@router.get("/user-presets/{preset_id}", response_model=UserPresetRead)
async def get_single_user_preset(
    preset_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserPresetRead:
    return await get_user_preset(session, user, preset_id)


@router.patch("/user-presets/{preset_id}", response_model=UserPresetRead)
async def patch_user_preset(
    preset_id: uuid.UUID,
    payload: UserPresetUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserPresetRead:
    return await update_user_preset(session, user, preset_id, payload)


@router.delete("/user-presets/{preset_id}", status_code=204)
async def remove_user_preset(
    preset_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_user_preset(session, user, preset_id)


# --- user roles -------------------------------------------------------------


@router.get("/user-roles", response_model=UserRoleList)
async def get_user_roles(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserRoleList:
    return UserRoleList(items=await list_user_roles(session, user))


@router.post("/user-roles", response_model=UserRoleRead, status_code=201)
async def post_user_role(
    payload: UserRoleCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserRoleRead:
    return await create_user_role(session, user, payload)


@router.patch("/user-roles/{role_id}", response_model=UserRoleRead)
async def patch_user_role(
    role_id: uuid.UUID,
    payload: UserRoleUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserRoleRead:
    return await update_user_role(session, user, role_id, payload)


@router.delete("/user-roles/{role_id}", status_code=204)
async def remove_user_role(
    role_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_user_role(session, user, role_id)
