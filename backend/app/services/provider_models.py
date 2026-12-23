from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Sequence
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
# Dedicated short timeout for the image-price lookup so a slow catalog never
# stalls the chat-settings picker. Cached in-process for AITUNNEL_PRICES_TTL.
AITUNNEL_PRICES_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
AITUNNEL_PRICES_TTL = 600.0

# Small in-process cache: {"fetched_at": monotonic seconds, "prices": dict}.
# Populated only on a successful fetch so a transient failure retries next time.
_aitunnel_prices_cache: dict[str, object] = {}
_aitunnel_prices_lock = asyncio.Lock()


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
        context_length: int | None = None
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
            context_length = _positive_int(item.get("context_length") or item.get("context_window"))
        if not value or len(value) > 200 or value in seen:
            continue
        seen.add(value)
        models.append(DiscoveredModel(id=value, provider=provider, context_length=context_length))
        if len(models) >= MAX_DISCOVERED_MODELS:
            break
    return sorted(models, key=lambda item: item.id.lower())


def _positive_int(value: object) -> int | None:
    """A positive integer from a provider field, else None (tolerant parsing)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        return int(value) if value > 0 and value.is_integer() else None
    if isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def _extract_model_ids(payload: object) -> list[str]:
    return [item.id for item in _extract_model_items(payload)]


def _is_aitunnel(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "api.aitunnel.ru" or host.endswith(".aitunnel.ru")


def _is_openrouter(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _usd_token_price(value: object) -> float | None:
    """Parse an OpenRouter ``pricing`` value (decimal string or number, USD/token)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        return None
    return number if number >= 0 else None


def _reclassify_openrouter_modalities(data: object, items: Sequence[DiscoveredModel]) -> None:
    """Route OpenRouter image-generation models into the ``images`` category.

    OpenRouter's /models entries carry ``modalities.output`` (and, on newer
    payloads, ``architecture.output_modalities``). Models that *produce* images
    must not stay in the chat pool; they are moved to the ``images`` category so
    they appear in the image-generation picker (idea: connect OpenRouter fully).
    """
    if not isinstance(data, dict):
        return
    raw_items = data.get("data")
    if not isinstance(raw_items, list):
        return
    modalities_by_id: dict[str, list[str]] = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        mid = entry.get("id")
        if not isinstance(mid, str):
            continue
        mod = entry.get("modalities")
        outputs: list[str] = []
        if isinstance(mod, dict):
            outputs = _modalities_list(mod.get("output"))
        if not outputs:
            arch = entry.get("architecture")
            if isinstance(arch, dict):
                outputs = _modalities_list(arch.get("output_modalities"))
        modalities_by_id[mid] = outputs
    for item in items:
        if "image" in modalities_by_id.get(item.id, []):
            item.category = "images"
            item.selectable = True
            item.inputs = ["text"]
            item.outputs = ["image"]
            item.price_unit = None


def _apply_openrouter_prices(
    data: object, items: Sequence[DiscoveredModel], rub_per_usd: float
) -> None:
    """Convert OpenRouter ``pricing`` (USD/token) into RUB per 1M tokens (7.18).

    OpenRouter's /models payload entries carry ``pricing.prompt``/``pricing.completion``
    as decimal strings in USD per token. Convert to the RUB-per-1M-token convention
    Synchro uses everywhere, at the rate the owner buys at. Only applied to chat
    (token-priced) models that did not already get an authoritative price.
    """
    if rub_per_usd <= 0:
        return
    if not isinstance(data, dict):
        return
    raw_items = data.get("data")
    if not isinstance(raw_items, list):
        return
    by_id: dict[str, dict] = {}
    for entry in raw_items:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            by_id[str(entry["id"])] = entry
    for item in items:
        if item.price_unit != "tokens" or item.input_price is not None:
            continue
        entry = by_id.get(item.id)
        if not isinstance(entry, dict):
            continue
        pricing = entry.get("pricing")
        if not isinstance(pricing, dict):
            continue
        prompt = _usd_token_price(pricing.get("prompt"))
        completion = _usd_token_price(pricing.get("completion"))
        if prompt is None and completion is None:
            continue
        item.price_unit = "tokens"
        item.input_price = None if prompt is None else round(prompt * 1_000_000 * rub_per_usd, 4)
        item.output_price = (
            None if completion is None else round(completion * 1_000_000 * rub_per_usd, 4)
        )


def _apply_openrouter_image_prices(
    data: object, items: Sequence[DiscoveredModel], rub_per_usd: float
) -> None:
    """Convert OpenRouter ``pricing.image`` (USD per image) into RUB per image.

    OpenRouter charges per generated image via the ``pricing.image`` field
    (USD). Image-generation models land in the ``images`` category but carry no
    token price, so they were previously shown without any price in the
    image-model picker. Populate ``price_from``/``price_unit`` so the picker can
    show a real per-image RUB cost at the owner's rate.
    """
    if rub_per_usd <= 0:
        return
    if not isinstance(data, dict):
        return
    raw_items = data.get("data")
    if not isinstance(raw_items, list):
        return
    by_id: dict[str, dict] = {}
    for entry in raw_items:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            by_id[str(entry["id"])] = entry
    for item in items:
        if item.category != "images" or item.price_from is not None:
            continue
        entry = by_id.get(item.id)
        if not isinstance(entry, dict):
            continue
        pricing = entry.get("pricing")
        if not isinstance(pricing, dict):
            continue
        per_image = _usd_token_price(pricing.get("image"))
        if per_image is None:
            continue
        item.price_unit = "image"
        item.price_from = round(per_image * rub_per_usd, 2)
        item.price_to = item.price_from


def _catalog_index(payload: object) -> dict[str, tuple[str, dict]]:
    if not isinstance(payload, dict):
        return {}
    index: dict[str, tuple[str, dict]] = {}
    for group, entries in payload.items():
        if not isinstance(entries, dict):
            continue
        for model_id, entry in entries.items():
            if isinstance(entry, dict):
                index[str(model_id)] = (str(group), entry)
    return index


def _price(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number < 0:
        return None
    return number


def _range(from_value: object, to_value: object) -> tuple[float | None, float | None]:
    start = _price(from_value)
    end = _price(to_value)
    if start is None and end is not None:
        start = end
    if end is None and start is not None:
        end = start
    return start, end


def _modalities_list(value: object) -> list[str]:
    """Coerce a catalog ``modalities.input/output`` value into a clean string list."""
    if not isinstance(value, list):
        return []
    seen: list[str] = []
    for entry in value:
        text = str(entry).strip().lower()
        if text and text not in seen:
            seen.append(text)
    return seen


def _apply_catalog_entry(item: DiscoveredModel, group: str, entry: dict) -> bool:
    """Apply one catalog entry to ``item``.

    Returns True when the entry carried explicit ``modalities`` (so a later
    id-hint pass must not override the authoritative capability markup).
    """
    item.category = group
    item.selectable = group == "chat"
    has_modalities = isinstance(entry.get("modalities"), dict)
    provider = entry.get("provider")
    if isinstance(provider, str) and provider.strip():
        item.provider = provider.strip()[:64]

    if group in {"chat", "embeddings", "rerank", "decisions"}:
        item.price_unit = "tokens"
        item.input_price = _price(entry.get("prompt_cost"))
        item.output_price = _price(entry.get("completion_cost"))
        # The public catalog's ``modalities`` is authoritative (text/image/audio/
        # video/file). Falling back to text-only keeps older/plain providers working
        # and avoids guessing vision from the id when real data is present.
        modalities = entry.get("modalities")
        inputs = modalities.get("input") if isinstance(modalities, dict) else None
        outputs = modalities.get("output") if isinstance(modalities, dict) else None
        item.inputs = _modalities_list(inputs) or ["text"]
        item.outputs = _modalities_list(outputs) or ["text"]
    elif group == "images":
        item.price_unit = "image"
        item.price_from, item.price_to = _range(
            entry.get("min_price_per_image"), entry.get("max_price_per_image")
        )
        item.inputs = ["text"]
        item.outputs = ["image"]
    elif group == "videos":
        item.price_unit = "second"
        item.price_from, item.price_to = _range(
            entry.get("min_price_per_second"), entry.get("max_price_per_second")
        )
        item.inputs = ["text"]
        item.outputs = ["video"]
    elif group == "transcriptions":
        item.price_unit = "minute"
        item.price_from, item.price_to = _range(
            entry.get("min_price_per_minute"), entry.get("max_price_per_minute")
        )
        if item.price_from is None:
            item.price_from = _price(entry.get("duration_cost"))
            item.price_to = item.price_from
        item.inputs = ["audio"]
        item.outputs = ["text"]
    elif group == "speech":
        item.price_unit = "characters"
        item.price_from = _price(entry.get("symbols_cost"))
        item.price_to = item.price_from
        item.inputs = ["text"]
        item.outputs = ["audio"]
    elif group == "moderations":
        item.price_unit = "request"
        if entry.get("free") is True:
            item.price_from = 0
            item.price_to = 0
    return has_modalities


def _apply_aitunnel_catalog(items: list[DiscoveredModel], payload: object) -> set[str]:
    """Apply the catalog; return ids whose capabilities came from ``modalities``."""
    catalog = _catalog_index(payload)
    authoritative: set[str] = set()
    by_id = {item.id: item for item in items}
    for item in items:
        entry = catalog.get(item.id)
        if entry is not None:
            if _apply_catalog_entry(item, entry[0], entry[1]):
                authoritative.add(item.id)

    # The public chat catalog is authoritative. Add chat models that the
    # endpoint list omitted, so every chat model can carry its RUB price.
    for model_id, (group, entry) in catalog.items():
        if group != "chat" or model_id in by_id:
            continue
        added = DiscoveredModel(id=model_id)
        if _apply_catalog_entry(added, group, entry):
            authoritative.add(model_id)
        items.append(added)
        by_id[model_id] = added

    for item in items:
        if item.category is None:
            item.category = "preset" if item.provider == "preset" else "other"
            item.selectable = item.category == "preset"
    return authoritative


def _mark_plain_chat_models(items: list[DiscoveredModel]) -> None:
    """Fallback when no catalog is available: every listed model is a chat model.

    Prices stay ``None``; the unit is still token-based so the picker labels the
    rows consistently with the other OpenAI-compatible providers.
    """
    for item in items:
        item.category = "chat"
        item.selectable = True
        item.price_unit = "tokens"


# Conservative substring hints for likely multimodal model ids. Kept minimal and
# documented so a false positive is unlikely; the authoritative source is the
# `vision_models` config list. "gemini" is intentionally NOT here (Gemini ids
# are mostly text-only and not all of them are vision).
_VISION_ID_HINTS = (
    "vision",
    "-vl",
    "/vl",
    "omni",
    "multimodal",
    "qwen2-vl",
    "minicpm-v",
)
# Versioned checkpoint suffixes of a configured vision model (e.g.
# `deepseek-v4.1-flash` -> `deepseek-v4.1-flash-1214`). Keeps vision working
# when a provider switches the default to a newer checkpoint of the same family.
_VISION_CHECKPOINT_RE = re.compile(r"^(?:\d{4}|latest|\d{4}-\d{2}-\d{2})$")


def is_configured_vision_model(model: str, vision_models: Sequence[str]) -> bool:
    """True when ``model`` matches an explicit vision model or its checkpoint."""
    lowered = (model or "").strip().lower()
    if not lowered:
        return False
    for raw in vision_models or ():
        base = str(raw or "").strip().lower()
        if not base:
            continue
        if lowered == base:
            return True
        if lowered.startswith(base + "-"):
            suffix = lowered[len(base) + 1 :]
            if _VISION_CHECKPOINT_RE.match(suffix):
                return True
    return False


def _apply_vision_markup(
    items: list[DiscoveredModel],
    vision_models: list[str],
    authoritative: set[str] | None = None,
) -> None:
    """Mark multimodal (text+image) chat models without over-marking.

    Capabilities come from the provider catalog's ``modalities`` when present
    (``authoritative`` ids are left untouched). For models without catalog
    modalities, an explicit ``settings.vision_models`` entry marks vision, and a
    conservative id hint is the last resort. Image-generation models
    (``outputs == ["image"]``) are never treated as image inputs.
    """
    authoritative = authoritative or set()

    for item in items:
        if item.category not in {"chat", "selectable"}:
            continue
        if item.outputs and "image" in item.outputs:
            continue
        lowered = item.id.lower()
        if is_configured_vision_model(item.id, vision_models):
            if "image" not in item.inputs:
                item.inputs = [*item.inputs, "image"]
            continue
        # Catalog said exactly what this model accepts; do not second-guess it.
        if item.id in authoritative:
            continue
        if any(hint in lowered for hint in _VISION_ID_HINTS) and "image" not in item.inputs:
            item.inputs = [*item.inputs, "image"]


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
    request_timeout: httpx.Timeout = DISCOVERY_TIMEOUT,
    proxy: str | None = None,
) -> object:
    try:
        async with httpx.AsyncClient(
            timeout=request_timeout, transport=transport, proxy=proxy
        ) as client:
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
    request_timeout: httpx.Timeout = DISCOVERY_TIMEOUT,
) -> object | None:
    try:
        return await _fetch_models(
            AITUNNEL_PUBLIC_CATALOG,
            {"Accept": "application/json"},
            transport,
            request_timeout,
        )
    except ValidationError:
        # Prices are best-effort: the model picker still works without them.
        logger.warning("AITunnel public catalog is unavailable", exc_info=True)
        return None


async def fetch_aitunnel_image_prices(
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, float]:
    """Best-effort map of AITunnel model id -> per-image RUB price (min).

    Fetches the AITunnel public catalog (no key is needed for it) with a short
    dedicated timeout, keeps only ``images``-group entries, maps
    ``model_id -> min_price_per_image`` (falling back to ``max_price_per_image``)
    and caches the result in-process for ``AITUNNEL_PRICES_TTL`` seconds so we
    never hit the network once per request. Never raises: on any error it logs a
    warning and returns ``{}`` so callers degrade to null prices. No secrets are
    involved (the public catalog is keyless), so nothing sensitive is logged.
    """
    now = time.monotonic()
    async with _aitunnel_prices_lock:
        global _aitunnel_prices_cache
        cached = _aitunnel_prices_cache
        fetched_at = cached.get("fetched_at")
        if fetched_at is not None and now - fetched_at < AITUNNEL_PRICES_TTL:
            return dict(cached.get("prices", {}))

        payload = await _fetch_aitunnel_catalog(transport, request_timeout=AITUNNEL_PRICES_TIMEOUT)
        if payload is None:
            # Transient failure: do not cache, retry on the next request.
            return {}
        prices: dict[str, float] = {}
        for model_id, (group, entry) in _catalog_index(payload).items():
            if group != "images":
                continue
            price = _price(entry.get("min_price_per_image"))
            if price is None:
                price = _price(entry.get("max_price_per_image"))
            if price is not None:
                prices[model_id] = price
        _aitunnel_prices_cache = {"fetched_at": now, "prices": prices}
        return prices


async def fetch_aitunnel_image_price_ranges(
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, tuple[float, float]]:
    """Best-effort map of AITunnel model id -> (min, max) per-image RUB price.

    Like :func:`fetch_aitunnel_image_prices` but keeps both ends of the range so
    callers can meter a single image at the average of ``min_price_per_image``
    and ``max_price_per_image``. Only ``images``-group entries with both bounds
    are returned. Cached in-process for ``AITUNNEL_PRICES_TTL`` seconds and
    never raises: on any error it logs a warning and returns ``{}`` so callers
    degrade to another price source. No secrets are involved.
    """
    now = time.monotonic()
    async with _aitunnel_image_ranges_lock:
        global _aitunnel_image_ranges_cache
        cached = _aitunnel_image_ranges_cache
        fetched_at = cached.get("fetched_at")
        if fetched_at is not None and now - fetched_at < AITUNNEL_PRICES_TTL:
            return dict(cached.get("ranges", {}))

        payload = await _fetch_aitunnel_catalog(transport, request_timeout=AITUNNEL_PRICES_TIMEOUT)
        if payload is None:
            return {}
        ranges: dict[str, tuple[float, float]] = {}
        for model_id, (group, entry) in _catalog_index(payload).items():
            if group != "images":
                continue
            lo, hi = _range(entry.get("min_price_per_image"), entry.get("max_price_per_image"))
            if lo is not None and hi is not None:
                ranges[model_id] = (lo, hi)
        _aitunnel_image_ranges_cache = {"fetched_at": now, "ranges": ranges}
        return ranges


# Small in-process cache for the grouped AITunnel catalog (group -> model -> entry).
# Populated only on a successful fetch so a transient failure retries next time.
_aitunnel_catalog_index_cache: dict[str, object] = {}
_aitunnel_catalog_index_lock = asyncio.Lock()

# Small in-process cache of per-image price RANGES (model_id -> (min, max)),
# used only to meter platform-key image spend at the catalog's real price.
_aitunnel_image_ranges_cache: dict[str, object] = {}
_aitunnel_image_ranges_lock = asyncio.Lock()
AITUNNEL_CATALOG_INDEX_TTL = 600.0
AITUNNEL_CATALOG_INDEX_TIMEOUT = httpx.Timeout(5.0, connect=3.0)


async def fetch_aitunnel_catalog_index(
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, dict[str, dict]]:
    """Best-effort grouped AITunnel public catalog: group -> model_id -> entry.

    Fetches the keyless AITunnel public catalog with a short dedicated timeout,
    reorganises the flat ``_catalog_index`` into ``{group: {model_id: entry}}``
    and caches it in-process for ``AITUNNEL_CATALOG_INDEX_TTL`` seconds so a slow
    catalog never stalls the per-category pickers. Never raises: on any error it
    logs a warning and returns ``{}`` so callers degrade to empty item lists. No
    secrets are involved (the public catalog is keyless); nothing sensitive is
    logged.
    """
    now = time.monotonic()
    async with _aitunnel_catalog_index_lock:
        global _aitunnel_catalog_index_cache
        cached = _aitunnel_catalog_index_cache
        fetched_at = cached.get("fetched_at")
        if fetched_at is not None and now - fetched_at < AITUNNEL_CATALOG_INDEX_TTL:
            index = cached.get("index")
            if isinstance(index, dict):
                return index
            return {}

        payload = await _fetch_aitunnel_catalog(
            transport,
            request_timeout=AITUNNEL_CATALOG_INDEX_TIMEOUT,
        )
        if payload is None:
            # Transient failure: do not cache, retry on the next request.
            return {}
        index: dict[str, dict[str, dict]] = {}
        for model_id, (group, entry) in _catalog_index(payload).items():
            index.setdefault(group, {})[model_id] = entry
        _aitunnel_catalog_index_cache = {"fetched_at": now, "index": index}
        return index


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

    # Optional per-provider proxy (idea 7.19): the form may pass it for an
    # unsaved profile, otherwise an owned profile's stored proxy is used so
    # discovery reaches providers blocked from this host (e.g. OpenRouter).
    proxy = (payload.proxy_url or "").strip()
    if not proxy and profile is not None and profile.proxy_url_encrypted:
        try:
            proxy = decrypt_secret(profile.proxy_url_encrypted, settings.secrets_key)
        except SecretsNotConfigured as exc:
            raise SecretsUnavailableError(str(exc)) from exc
        except SecretDecryptionError as exc:
            raise SecretsUnavailableError("stored provider proxy cannot be decrypted") from exc

    headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}"}
    data = await _fetch_models(f"{base_url}/models", headers, transport, proxy=proxy or None)
    items = _extract_model_items(data)
    if not items:
        raise ValidationError("API не вернул список моделей.")

    authoritative: set[str] = set()
    is_aitunnel = _is_aitunnel(base_url)
    is_openrouter = _is_openrouter(base_url)
    if is_aitunnel:
        catalog = await _fetch_aitunnel_catalog(transport)
        if catalog is not None:
            authoritative = _apply_aitunnel_catalog(items, catalog)
        else:
            _mark_plain_chat_models(items)
    else:
        _mark_plain_chat_models(items)
        if is_openrouter:
            # OpenRouter image-generation models use modalities.output == image.
            _reclassify_openrouter_modalities(data, items)
            # Price conversion rate (idea 7.18): the dialog sends the owner's rate
            # for an unsaved profile; a saved profile carries it; env is the last
            # fallback. USD/token -> RUB per 1M tokens.
            rate = payload.rub_per_usd
            if rate is None and profile is not None:
                rate = profile.rub_per_usd
            rub_per_usd = (
                float(rate) if rate and rate > 0 else float(settings.openrouter_rub_per_usd)
            )
            _apply_openrouter_prices(data, items, rub_per_usd)
            # OpenRouter image-generators are charged per image (pricing.image),
            # not per token — give them a real per-image RUB price too.
            _apply_openrouter_image_prices(data, items, rub_per_usd)

    # Catalog modalities win; explicit config and id hints only fill gaps.
    _apply_vision_markup(items, settings.vision_models, authoritative)

    # Persist provider-advertised context lengths (Step 2.6.8 §6.3) into the
    # owning profile so the estimator/compaction can use them later. Best-effort
    # and safe: only positive ints for selectable chat models are written, and a
    # failure to persist never fails the discovery response.
    if profile is not None:
        try:
            _merge_discovered_windows(profile, items)
            profile.discovered_models = [model.model_dump() for model in items]
            await session.commit()
        except Exception:  # pragma: no cover - defensive, discovery must not break
            logger.warning(
                "could not persist discovered context windows into profile %s",
                profile.id,
                exc_info=True,
            )
            await session.rollback()

    return ModelDiscoveryResult(
        models=[item.id for item in items],
        items=items,
        price_currency="RUB" if is_aitunnel else ("USD" if is_openrouter else None),
    )


def _merge_discovered_windows(profile, items: list[DiscoveredModel]) -> None:
    """Merge discovered context lengths into ``profile.model_context_windows``."""
    discovered: dict[str, int] = {}
    for model in items:
        if not model.selectable or model.context_length is None:
            continue
        discovered[model.id] = model.context_length
    if not discovered:
        return
    merged = dict(profile.model_context_windows or {})
    merged.update(discovered)
    profile.model_context_windows = merged
