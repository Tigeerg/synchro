"""Single source for the public health payload (code audit 2026-11-15).

Both ``GET /health`` (root, for infrastructure probes) and
``GET /api/v1/health`` (API router) return the same shape; keep the values in
one place so they cannot drift.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.services.platform_providers import effective_platform_provider

logger = logging.getLogger(__name__)


def health_payload(
    settings: Settings,
    *,
    provider: str | None = None,
    provider_source: str | None = None,
) -> dict[str, str]:
    """Build the public health payload.

    ``provider`` carries the effective provider (kind of an enabled platform
    provider) and ``provider_source`` says whether it came from the platform
    (a DB-backed ``PlatformProvider`` row) or the environment. When no platform
    provider is available, ``None`` falls back to the env values.
    """
    return {
        "status": "ok",
        "version": settings.version,
        "environment": settings.environment,
        "provider": provider if provider is not None else settings.ai_provider,
        "provider_source": provider_source if provider_source is not None else "env",
    }


async def resolve_provider_source(
    session: AsyncSession, settings: Settings
) -> tuple[str | None, str]:
    """Resolve the effective provider kind/source, never failing the probe.

    A database outage must not turn a health check into a 500: any failure is
    logged as a warning and falls back to ``(None, "env")`` so the caller
    reports the environment provider.
    """
    try:
        provider = await effective_platform_provider(session)
    except Exception:  # noqa: BLE001 - a broken DB must never break health
        logger.warning("health provider lookup failed; falling back to env", exc_info=True)
        return None, "env"
    if provider is not None:
        return provider.kind, "platform"
    return None, "env"
