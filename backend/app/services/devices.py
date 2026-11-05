from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_device_key
from app.models.user import DeviceKey, User
from app.schemas.auth import DeviceKeyCreate, DeviceKeyCreated, DeviceKeyRead
from app.services.errors import NotFoundError


async def list_devices(session: AsyncSession, user: User) -> list[DeviceKeyRead]:
    devices = await session.scalars(
        select(DeviceKey)
        .where(DeviceKey.user_id == user.id, DeviceKey.revoked_at.is_(None))
        .order_by(DeviceKey.created_at.desc())
    )
    return [DeviceKeyRead.model_validate(item) for item in devices]


async def create_device(
    session: AsyncSession, user: User, payload: DeviceKeyCreate
) -> DeviceKeyCreated:
    plaintext, prefix, key_hash = generate_device_key()
    device = DeviceKey(
        user_id=user.id,
        name=payload.name.strip(),
        key_prefix=prefix,
        key_hash=key_hash,
        created_at=datetime.now(UTC),
    )
    session.add(device)
    await session.commit()
    await session.refresh(device)
    return DeviceKeyCreated(device=DeviceKeyRead.model_validate(device), key=plaintext)


async def revoke_device(session: AsyncSession, user: User, device_id: uuid.UUID) -> None:
    device = await session.scalar(
        select(DeviceKey).where(DeviceKey.id == device_id, DeviceKey.user_id == user.id)
    )
    if device is None:
        raise NotFoundError("device not found")
    device.revoked_at = datetime.now(UTC)
    await session.commit()
