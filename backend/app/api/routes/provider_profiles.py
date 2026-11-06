from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.provider_profiles import (
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
    ProviderProfileCreate,
    ProviderProfileList,
    ProviderProfileRead,
    ProviderProfileUpdate,
)
from app.services.provider_models import discover_models
from app.services.provider_profiles import (
    create_profile,
    delete_profile,
    list_profiles,
    read_profile,
    update_profile,
)

router = APIRouter(prefix="/provider-profiles", tags=["provider-profiles"])


@router.get("", response_model=ProviderProfileList)
async def get_provider_profiles(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProviderProfileList:
    return ProviderProfileList(items=await list_profiles(session, user))


@router.post("", response_model=ProviderProfileRead, status_code=201)
async def post_provider_profile(
    payload: ProviderProfileCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProviderProfileRead:
    return await create_profile(session, settings, user, payload)


@router.post("/discover-models", response_model=ModelDiscoveryResult)
async def post_discover_models(
    payload: ModelDiscoveryRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ModelDiscoveryResult:
    return await discover_models(session, settings, user, payload)


@router.get("/{profile_id}", response_model=ProviderProfileRead)
async def get_provider_profile(
    profile_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProviderProfileRead:
    return await read_profile(session, user, profile_id)


@router.patch("/{profile_id}", response_model=ProviderProfileRead)
async def patch_provider_profile(
    profile_id: uuid.UUID,
    payload: ProviderProfileUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProviderProfileRead:
    return await update_profile(session, settings, user, profile_id, payload)


@router.delete("/{profile_id}", status_code=204)
async def remove_provider_profile(
    profile_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_profile(session, user, profile_id)
