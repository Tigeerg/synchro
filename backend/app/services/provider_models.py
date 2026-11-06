from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import (
    SecretDecryptionError,
    SecretsNotConfigured,
    decrypt_secret,
)
from app.models.user import User
from app.schemas.provider_profiles import ModelDiscoveryRequest, ModelDiscoveryResult
from app.services.errors import (
    NotFoundError,
    SecretsUnavailableError,
    ValidationError,
)
from app.services.provider_profiles import find_profile, normalize_base_url

logger = logging.getLogger(__name__)

MAX_DISCOVERED_MODELS = 500
MAX_DISCOVERY_BYTES = 1_000_000
DISCOVERY_TIMEOUT = httpx.Timeout(20.0, connect=10.0)


def _extract_model_ids(payload: object) -> list[str]:
    """Accept the common OpenAI-style shape and a few simple alternatives."""
    raw_items: object = payload
    if isinstance(payload, dict):
        raw_items = payload.get("data")
        if not isinstance(raw_items, list):
            raw_items = payload.get("models")
    if not isinstance(raw_items, list):
        return []

    seen: set[str] = set()
    models: list[str] = []
    for item in raw_items:
        value: str | None = None
        if isinstance(item, str):
            value = item.strip()
        elif isinstance(item, dict):
            for key in ("id", "name", "model"):
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    value = candidate.strip()
                    break
        if not value or len(value) > 200 or value in seen:
            continue
        seen.add(value)
        models.append(value)
        if len(models) >= MAX_DISCOVERED_MODELS:
            break
    return sorted(models, key=str.lower)


def _discovery_error(status_code: int) -> ValidationError:
    if status_code in {401, 403}:
        return ValidationError("API отклонил ключ. Проверьте ключ и доступ к моделям.")
    if status_code == 404:
        return ValidationError(
            "По этому адресу нет списка моделей. Обычно base URL заканчивается на /v1."
        )
    if status_code == 429:
        return ValidationError("API временно ограничил запросы. Попробуйте через минуту.")
    if status_code >= 500:
        return ValidationError("API временно недоступен. Попробуйте позже.")
    return ValidationError(f"API вернул HTTP {status_code}.")


async def _fetch_models(
    url: str,
    headers: dict[str, str],
    transport: httpx.AsyncBaseTransport | None = None,
) -> object:
    try:
        async with httpx.AsyncClient(timeout=DISCOVERY_TIMEOUT, transport=transport) as client:
            async with client.stream("GET", url, headers=headers) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise _discovery_error(response.status_code)

                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_DISCOVERY_BYTES:
                        raise ValidationError("API вернул слишком большой список моделей.")
    except httpx.HTTPError as exc:
        logger.warning(
            "model discovery network error host=%s",
            urlsplit(url).netloc,
            exc_info=True,
        )
        raise ValidationError("Не удалось подключиться к API. Проверьте адрес и сеть.") from exc

    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError("API вернул не JSON. Проверьте адрес и ключ.") from exc


async def discover_models(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: ModelDiscoveryRequest,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ModelDiscoveryResult:
    """Fetch model ids from an OpenAI-compatible ``/models`` endpoint.

    The key is either supplied by the form or decrypted from an owned profile.
    It is never logged or returned.
    """
    profile = None
    if payload.profile_id is not None:
        profile = await find_profile(session, user.id, payload.profile_id)
        if profile is None:
            raise NotFoundError("provider profile not found")

    base_source = (payload.base_url or "").strip()
    if not base_source and profile is not None:
        base_source = (profile.base_url or "").strip()
    if not base_source:
        raise ValidationError("base_url is required to discover models")
    base_url = normalize_base_url("openai_compatible", base_source)
    if not base_url:
        raise ValidationError("base_url is required to discover models")

    api_key = (payload.api_key or "").strip()
    if not api_key and profile is not None and profile.api_key_encrypted:
        try:
            api_key = decrypt_secret(profile.api_key_encrypted, settings.secrets_key)
        except SecretsNotConfigured as exc:
            raise SecretsUnavailableError(str(exc)) from exc
        except SecretDecryptionError as exc:
            raise SecretsUnavailableError("stored API key cannot be decrypted") from exc
    if not api_key:
        raise ValidationError("api_key is required to discover models")

    headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}"}
    data = await _fetch_models(f"{base_url}/models", headers, transport)
    models = _extract_model_ids(data)
    if not models:
        raise ValidationError("API не вернул список моделей.")
    return ModelDiscoveryResult(models=models)
