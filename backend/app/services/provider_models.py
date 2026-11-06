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
from app.schemas.provider_profiles import (
    DiscoveredModel,
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
)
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
AITUNNEL_PUBLIC_CATALOG = "https://api.aitunnel.ru/public/aitunnel/models"


def _extract_model_items(payload: object) -> list[DiscoveredModel]:
    """Accept the common OpenAI-style shape and a few simple alternatives."""
    raw_items: object = payload
    if isinstance(payload, dict):
        raw_items = payload.get("data")
        if not isinstance(raw_items, list):
            raw_items = payload.get("models")
    if not isinstance(raw_items, list):
        return []

    seen: set[str] = set()
    models: list[DiscoveredModel] = []
    for item in raw_items:
        value: str | None = None
        provider: str | None = None
        if isinstance(item, str):
            value = item.strip()
        elif isinstance(item, dict):
            for key in ("id", "name", "model"):
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    value = candidate.strip()
                    break
            for key in ("owned_by", "provider"):
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    provider = candidate.strip()[:64]
                    break
        if not value or len(value) > 200 or value in seen:
            continue
        seen.add(value)
        models.append(DiscoveredModel(id=value, provider=provider))
        if len(models) >= MAX_DISCOVERED_MODELS:
            break
    return sorted(models, key=lambda item: item.id.lower())


def _extract_model_ids(payload: object) -> list[str]:
    return [item.id for item in _extract_model_items(payload)]


def _is_aitunnel(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "api.aitunnel.ru" or host.endswith(".aitunnel.ru")


def _catalog_entries(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        return {}
    chat = payload.get("chat")
    return chat if isinstance(chat, dict) else {}


def _price(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number < 0:
        return None
    return number


def _apply_aitunnel_catalog(items: list[DiscoveredModel], payload: object) -> None:
    catalog = _catalog_entries(payload)
    for item in items:
        entry = catalog.get(item.id)
        if not isinstance(entry, dict):
            continue
        provider = entry.get("provider")
        if isinstance(provider, str) and provider.strip():
            item.provider = provider.strip()[:64]
        item.input_price = _price(entry.get("prompt_cost"))
        item.output_price = _price(entry.get("completion_cost"))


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


async def _fetch_aitunnel_catalog(
    transport: httpx.AsyncBaseTransport | None,
) -> object | None:
    try:
        return await _fetch_models(
            AITUNNEL_PUBLIC_CATALOG,
            {"Accept": "application/json"},
            transport,
        )
    except ValidationError:
        # Prices are best-effort: the model picker still works without them.
        logger.warning("AITunnel public catalog is unavailable", exc_info=True)
        return None


async def discover_models(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: ModelDiscoveryRequest,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ModelDiscoveryResult:
    """Fetch model ids from an OpenAI-compatible ``/models`` endpoint.

    For AITunnel the public RUB price catalog is merged in as well. The key is
    either supplied by the form or decrypted from an owned profile and is never
    logged or returned.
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
    items = _extract_model_items(data)
    if not items:
        raise ValidationError("API не вернул список моделей.")

    if _is_aitunnel(base_url):
        catalog = await _fetch_aitunnel_catalog(transport)
        if catalog is not None:
            _apply_aitunnel_catalog(items, catalog)

    return ModelDiscoveryResult(models=[item.id for item in items], items=items)
