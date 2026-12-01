from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.config import get_settings as get_config_settings
from app.models.server_setting import ServerSetting
from app.services.errors import ValidationError

# Valid tiers for a user account (Step 2.10.1/2.10.2).
TIERS = ("byok", "managed", "trial")

# Keys the owner may edit from the admin panel, in the order they are reported.
EDITABLE_KEYS = (
    "invite_only",
    "default_tier",
    "default_quota_tokens",
    "default_quota_rub",
    "trial_days",
    "trial_quota_tokens",
    "trial_quota_rub",
    # RUB exchange rate for OpenRouter catalog prices (idea 7.18), editable from
    # the admin settings. None = fall back to the SYNCHRO_OPENROUTER_RUB_PER_USD
    # env value (see effective_openrouter_rub_per_usd).
    "openrouter_rub_per_usd",
)

# Built-in defaults used when no `server_settings` row exists. ``invite_only``
# is special-cased: the DB row, when present, overrides the ``SYNCHRO_INVITE_ONLY``
# env fallback (see ``effective_invite_only``); the built-in default here mirrors
# the env default (False) so a fresh DB keeps the current behavior.
DEFAULT_SETTINGS: dict[str, Any] = {
    "invite_only": False,
    "default_tier": "byok",
    "default_quota_tokens": None,
    "default_quota_rub": None,
    "trial_days": 14,
    "trial_quota_tokens": None,
    "trial_quota_rub": None,
    "openrouter_rub_per_usd": None,
}


def _coerce_optional_int(key: str, value: Any) -> int | None:
    """Validate an optional non-negative integer setting."""
    if value is None:
        return None
    try:
        as_int = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{key} must be a non-negative integer") from exc
    if as_int < 0:
        raise ValidationError(f"{key} must be a non-negative integer")
    return as_int


def _coerce_optional_float(key: str, value: Any) -> float | None:
    """Validate an optional non-negative numeric setting."""
    if value is None:
        return None
    try:
        as_float = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{key} must be a non-negative number") from exc
    if not math.isfinite(as_float) or as_float < 0:
        raise ValidationError(f"{key} must be a non-negative number")
    return as_float


def _validate_patch(patch: dict[str, Any]) -> dict[str, Any]:
    """Validate an owner patch and return normalized values for each known key.

    Unknown keys are rejected (422) so a typo cannot silently persist nothing.
    """
    unknown = set(patch) - set(EDITABLE_KEYS)
    if unknown:
        raise ValidationError(f"unknown server setting key(s): {', '.join(sorted(unknown))}")

    validated: dict[str, Any] = {}
    for key in EDITABLE_KEYS:
        if key not in patch:
            continue
        value = patch[key]
        if key == "invite_only":
            if not isinstance(value, bool):
                raise ValidationError("invite_only must be a boolean")
            validated[key] = value
        elif key == "default_tier":
            if value not in TIERS:
                raise ValidationError(f"default_tier must be one of: {', '.join(TIERS)}")
            validated[key] = value
        elif key == "trial_days":
            if not isinstance(value, bool) and isinstance(value, int) and value >= 0:
                validated[key] = value
            else:
                coerce = _coerce_optional_int(key, value)
                if coerce is None:
                    raise ValidationError("trial_days must be a non-negative integer")
                validated[key] = coerce
        elif key in ("default_quota_tokens", "trial_quota_tokens"):
            validated[key] = _coerce_optional_int(key, value)
        else:  # default_quota_rub, trial_quota_rub
            validated[key] = _coerce_optional_float(key, value)
    return validated


async def _load_rows(session: AsyncSession) -> dict[str, Any]:
    rows = await session.scalars(select(ServerSetting))
    return {row.key: row.value for row in rows}


async def get_settings(session: AsyncSession) -> dict[str, Any]:
    """Return every editable setting merged over the built-in defaults.

    Includes all seven editable keys; absent rows yield the built-in default
    (``invite_only`` uses ``False`` here — the env fallback is resolved
    separately by :func:`effective_invite_only`).
    """
    stored = await _load_rows(session)
    merged = dict(DEFAULT_SETTINGS)
    merged.update(stored)
    return merged


async def update_settings(
    session: AsyncSession, patch: dict[str, Any], actor_id: Any
) -> dict[str, Any]:
    """Validate and persist a partial settings patch, then audit it.

    Only keys present in ``patch`` are written (single-row-per-key upsert).
    Returns the full merged settings (same shape as :func:`get_settings`).
    The audit row is recorded best-effort and never fails the settings update.
    """
    validated = _validate_patch(patch)
    for key, value in validated.items():
        row = await session.get(ServerSetting, key)
        if row is None:
            session.add(ServerSetting(key=key, value=value))
        else:
            row.value = value
    await session.commit()

    from app.services.audit import record

    await record(
        session,
        actor_id,
        "settings.update",
        target_type="server_settings",
        details={"keys": list(validated.keys())},
    )
    return await get_settings(session)


async def effective_invite_only(session: AsyncSession, settings: Settings | None = None) -> bool:
    """Whether registration is invite-only.

    A ``server_settings.invite_only`` row overrides the environment; when the
    row is absent the value falls back to ``settings.invite_only`` (the
    ``SYNCHRO_INVITE_ONLY`` env variable). ``settings`` defaults to the cached
    application settings when not supplied.
    """
    settings = settings or get_config_settings()
    row = await session.get(ServerSetting, "invite_only")
    if row is not None:
        return bool(row.value)
    return bool(settings.invite_only)


async def effective_openrouter_rub_per_usd(
    session: AsyncSession, settings: Settings | None = None
) -> float:
    """RUB/USD rate for OpenRouter price conversion (idea 7.18).

    An editable ``server_settings.openrouter_rub_per_usd`` row wins; otherwise
    fall back to the ``SYNCHRO_OPENROUTER_RUB_PER_USD`` env value (default 90.0).
    A non-positive stored value is treated as unset (fall back to env).
    """
    settings = settings or get_config_settings()
    row = await session.get(ServerSetting, "openrouter_rub_per_usd")
    if row is not None and isinstance(row.value, (int, float)) and row.value > 0:
        return float(row.value)
    return float(settings.openrouter_rub_per_usd)


async def defaults_for_new_user(
    session: AsyncSession, settings: Settings | None = None
) -> dict[str, Any]:
    """Return the tier and quota defaults applied to a new non-invited account.

    Returns a flat dict with ``tier`` plus the ``default_quota_*`` and
    ``trial_*`` values from :func:`get_settings`. ``settings`` is accepted for
    parity with :func:`effective_invite_only` but unused here (these defaults
    have no env fallback).
    """
    merged = await get_settings(session)
    return {
        "tier": merged["default_tier"],
        "default_quota_tokens": merged["default_quota_tokens"],
        "default_quota_rub": merged["default_quota_rub"],
        "trial_days": merged["trial_days"],
        "trial_quota_tokens": merged["trial_quota_tokens"],
        "trial_quota_rub": merged["trial_quota_rub"],
    }
