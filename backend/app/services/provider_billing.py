from __future__ import annotations

import json
import logging
import uuid
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import SecretDecryptionError, SecretsNotConfigured, decrypt_secret
from app.models.provider_billing import ProviderBilling
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.schemas.provider_billing import ProviderBillingRefreshRequest, validate_group_by
from app.services.errors import ServiceError, ValidationError

logger = logging.getLogger(__name__)

BILLING_TIMEOUT = httpx.Timeout(25.0, connect=10.0)
_MAX_BILLING_BYTES = 2_000_000


class ProviderBillingError(ServiceError):
    """The AITunnel billing API could not be reached or answered cleanly."""

    status_code = 502
    code = "provider_billing_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _is_aitunnel(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "api.aitunnel.ru" or host.endswith(".aitunnel.ru")


async def resolve_aitunnel_profile(session: AsyncSession, user: User) -> ProviderProfile | None:
    """Find the owner's enabled AITunnel provider profile carrying an API key.

    Prefers the user's default provider profile when it is an AITunnel profile:
    that is what the product actually routes chat traffic through. Otherwise
    falls back to the first enabled AITunnel profile with a stored key. Mock or
    non-AITunnel profiles are never returned, so a bad default cannot silently
    use a different provider.
    """
    candidates: list[ProviderProfile] = []

    async def _load(profile_id: uuid.UUID) -> ProviderProfile | None:
        profile = await session.get(ProviderProfile, profile_id)
        if (
            profile is not None
            and profile.user_id == user.id
            and profile.enabled
            and profile.api_key_encrypted
            and profile.kind != "mock"
            and _is_aitunnel(profile.base_url or "")
        ):
            return profile
        return None

    if user.default_provider_profile_id is not None:
        preferred = await _load(user.default_provider_profile_id)
        if preferred is not None:
            return preferred

    rows = (
        await session.scalars(
            select(ProviderProfile).where(
                ProviderProfile.user_id == user.id,
                ProviderProfile.enabled.is_(True),
            )
        )
    ).all()
    for profile in rows:
        if (
            profile.api_key_encrypted
            and profile.kind != "mock"
            and _is_aitunnel(profile.base_url or "")
        ):
            candidates.append(profile)
    return candidates[0] if candidates else None


def _decrypt_key(settings: Settings, profile: ProviderProfile) -> str:
    try:
        return decrypt_secret(profile.api_key_encrypted or "", settings.secrets_key)
    except (SecretsNotConfigured, SecretDecryptionError) as exc:
        raise ProviderBillingError(
            "stored AITunnel API key cannot be decrypted; check SYNCHRO_SECRETS_KEY"
        ) from exc


async def fetch_usage(
    settings: Settings,
    *,
    api_key: str,
    base_url: str,
    period: str | None = None,
    from_: str | None = None,
    to: str | None = None,
    timezone: str = "UTC",
    group_by: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    """Call ``GET {base}/aitunnel/usage`` and return the parsed JSON payload.

    Read-only and never surfaces the API key in logs or errors. The AITunnel
    billing endpoint returns per-key spend (requests, cost_rub, tokens) with
    optional grouping by day/model/endpoint/user.
    """
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderBillingError("AITunnel profile has no base_url")
    url = f"{base}/aitunnel/usage"
    params: dict[str, str] = {}
    if period:
        params["period"] = period
    if from_:
        params["from"] = from_
    if to:
        params["to"] = to
    params["timezone"] = timezone
    params["group_by"] = validate_group_by(group_by)

    headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}"}
    try:
        async with httpx.AsyncClient(timeout=BILLING_TIMEOUT, transport=transport) as client:
            async with client.stream("GET", url, headers=headers, params=params) as response:
                if response.status_code == 404:
                    raise ProviderBillingError("AITunnel has no usage API at this address (404)")
                if response.status_code == 401:
                    raise ProviderBillingError("AITunnel rejected the billing request key (401)")
                if response.status_code >= 400:
                    await response.aread()
                    raise ProviderBillingError(
                        f"AITunnel billing request failed with HTTP {response.status_code}"
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > _MAX_BILLING_BYTES:
                        raise ProviderBillingError("AITunnel usage response too large")
    except httpx.HTTPError as exc:
        logger.warning("aitunnel_usage_network_error host=%s", urlsplit(url).netloc, exc_info=True)
        raise ProviderBillingError("could not reach the AITunnel billing API") from exc

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderBillingError("AITunnel usage returned non-JSON") from exc
    if not isinstance(payload, dict):
        raise ProviderBillingError("AITunnel usage returned an unexpected payload")
    return payload


async def _store_snapshot(
    session: AsyncSession,
    user: User,
    profile: ProviderProfile,
    payload: dict,
    params,
) -> ProviderBilling:
    totals = payload.get("totals") or {}
    usage = totals.get("usage") or {}
    if not isinstance(totals, dict) or not isinstance(usage, dict):
        raise ValidationError("AITunnel usage response missing totals/usage")

    period_block = payload.get("period") or {}

    def _money(value: object) -> object:
        from decimal import Decimal

        try:
            return Decimal(str(value))
        except Exception:  # noqa: BLE001 - tolerate a bad numeric
            return Decimal("0")

    def _int(value: object) -> int:
        try:
            return int(value or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _datetime(value: object):
        from datetime import datetime

        if not isinstance(value, str):
            return None
        try:
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)
        except ValueError:
            return None

    snapshot = ProviderBilling(
        user_id=user.id,
        provider_profile_id=profile.id,
        period_preset=(
            params.get("period")
            or (period_block.get("preset") if isinstance(period_block, dict) else None)
        ),
        group_by=validate_group_by(params.get("group_by") or ""),
        timezone=params.get("timezone") or "UTC",
        from_date=_datetime(period_block.get("from")) if isinstance(period_block, dict) else None,
        to_date=_datetime(period_block.get("to")) if isinstance(period_block, dict) else None,
        requests=_int(totals.get("requests")),
        cost_rub=_money(totals.get("cost_rub")),
        tool_cost_rub=_money(totals.get("tool_cost_rub")),
        log_cost_rub=_money(totals.get("log_cost_rub")),
        cache_savings_rub=_money(totals.get("cache_savings_rub")),
        discount_savings_rub=_money(totals.get("discount_savings_rub")),
        prompt_tokens=_int(usage.get("prompt_tokens")),
        completion_tokens=_int(usage.get("completion_tokens")),
        cached_tokens=_int(usage.get("cached_tokens")),
        reasoning_tokens=_int(usage.get("reasoning_tokens")),
        data=payload.get("data") if isinstance(payload.get("data"), list) else None,
    )
    session.add(snapshot)
    await session.commit()
    await session.refresh(snapshot)
    return snapshot


async def refresh_billing_snapshot(
    session: AsyncSession,
    settings: Settings,
    user: User,
    request: ProviderBillingRefreshRequest,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderBilling:
    """Fetch a fresh AITunnel usage snapshot for the owner's key and store it."""
    profile = await resolve_aitunnel_profile(session, user)
    if profile is None:
        raise ValidationError(
            "no enabled AITunnel provider profile with a key; add one or enable it first"
        )
    api_key = _decrypt_key(settings, profile)

    params = request.model_dump(by_alias=True)
    from_ = params.get("from")
    to = params.get("to")
    payload = await fetch_usage(
        settings,
        api_key=api_key,
        base_url=profile.base_url or "",
        period=request.period,
        from_=from_.isoformat() if from_ is not None else None,
        to=to.isoformat() if to is not None else None,
        timezone=request.timezone,
        group_by=request.group_by,
        transport=transport,
    )
    return await _store_snapshot(session, user, profile, payload, params)


async def list_billing_snapshots(
    session: AsyncSession,
    user_id: uuid.UUID,
    limit: int = 20,
) -> list[ProviderBilling]:
    if limit <= 0:
        limit = 20
    rows = (
        await session.scalars(
            select(ProviderBilling)
            .where(ProviderBilling.user_id == user_id)
            .order_by(ProviderBilling.created_at.desc())
            .limit(limit)
        )
    ).all()
    return list(rows)
