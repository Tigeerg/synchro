from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.auth import (
    DeviceKeyCreate,
    DeviceKeyCreated,
    DeviceKeyList,
)
from app.services.devices import create_device, list_devices, revoke_device

router = APIRouter(prefix="/devices", tags=["devices"])


@router.get("", response_model=DeviceKeyList)
async def get_devices(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DeviceKeyList:
    return DeviceKeyList(items=await list_devices(session, user))


@router.post("", response_model=DeviceKeyCreated, status_code=201)
async def post_device(
    payload: DeviceKeyCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DeviceKeyCreated:
    return await create_device(session, user, payload)


@router.delete("/{device_id}", status_code=204)
async def remove_device(
    device_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await revoke_device(session, user, device_id)
