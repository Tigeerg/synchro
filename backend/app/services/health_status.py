"""Single source for the public health payload (code audit 2026-11-15).

Both ``GET /health`` (root, for infrastructure probes) and
``GET /api/v1/health`` (API router) return the same shape; keep the values in
one place so they cannot drift.
"""

from __future__ import annotations

from app.core.config import Settings


def health_payload(settings: Settings) -> dict[str, str]:
    return {
        "status": "ok",
        "version": settings.version,
        "environment": settings.environment,
        "provider": settings.ai_provider,
    }
