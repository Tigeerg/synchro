from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_preset
from app.models.user import User
from app.models.user_preset_access import UserPresetAccess
from app.services.errors import NotFoundError, ValidationError


async def list_preset_access(session: AsyncSession, user_id: uuid.UUID) -> list[str]:
    """Return the user's allow-listed preset keys (sorted; empty = unrestricted).

    The caller is responsible for confirming the user exists (already done by
    the admin route before it calls here).
    """
    rows = await session.scalars(
        select(UserPresetAccess.preset_key)
        .where(UserPresetAccess.user_id == user_id)
        .order_by(UserPresetAccess.preset_key.asc())
    )
    return list(rows)


async def replace_preset_access(
    session: AsyncSession,
    user_id: uuid.UUID,
    keys: list[str],
    granted_by: uuid.UUID,
) -> list[str]:
    """Replace the user's preset allow-list (Step 2.10.2, A4).

    Validates the target user exists (404) and every key is a known catalog
    preset (422) before touching rows, then deletes the old set and inserts the
    new one. An empty list removes the restriction entirely (back to
    unrestricted). Duplicate keys are deduped; the returned list is the applied
    set.
    """
    if await session.get(User, user_id) is None:
        raise NotFoundError("user not found")

    unknown = [key for key in keys if get_preset(key) is None]
    if unknown:
        raise ValidationError(f"unknown preset key(s): {', '.join(sorted(set(unknown)))}")

    deduped: list[str] = []
    seen: set[str] = set()
    for key in keys:
        if key not in seen:
            seen.add(key)
            deduped.append(key)

    await session.execute(delete(UserPresetAccess).where(UserPresetAccess.user_id == user_id))
    for key in deduped:
        session.add(UserPresetAccess(user_id=user_id, preset_key=key, granted_by=granted_by))
    await session.commit()
    return deduped


async def allowed_preset_keys(session: AsyncSession, user: User) -> set[str] | None:
    """Return the preset allow-list for ``user``, or ``None`` when unrestricted.

    ``None`` means every catalog preset is available — true for the platform
    owner and for any user with no `user_preset_access` rows. Otherwise the
    returned set is the only presets the user may use.
    """
    if user.is_owner:
        return None
    rows = await session.scalars(
        select(UserPresetAccess.preset_key).where(UserPresetAccess.user_id == user.id)
    )
    keys = set(rows)
    if not keys:
        return None
    return keys
