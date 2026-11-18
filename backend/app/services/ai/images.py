from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import logging
import socket
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.image_usage import ImageUsage
from app.models.user import User
from app.services.ai.http_errors import provider_http_error
from app.services.ai.requests_cost import fetch_aitunnel_request_cost_rub
from app.services.platform_providers import (
    provider_config_from_platform,
    resolve_platform_provider_for_user,
)
from app.services.provider_models import (
    _is_aitunnel,
    fetch_aitunnel_image_price_ranges,
    fetch_aitunnel_image_prices,
)
from app.services.provider_resolution import (
    NO_PROVIDER_CONFIGURED_MESSAGE,
    _decrypted_api_key,
    resolve_conversation_profile,
)

logger = logging.getLogger(__name__)

# Generated images are capped well below the workspace per-file limit so a single
# tool call can never corner a project quota with an oversized image.
DEFAULT_IMAGE_MAX_BYTES = 20 * 1024 * 1024  # 20 MB

# Supported generation sizes across common image models (gpt-image, dall-e).
# Anything else is dropped and the provider default is used, so an unsupported
# size can never turn a good request into a provider HTTP 400.
ALLOWED_IMAGE_SIZES = frozenset(
    {"1024x1024", "1536x1024", "1024x1536", "1792x1024", "1024x1792", "auto"}
)


def normalize_image_size(size: str | None) -> str | None:
    """Return a supported size, or None to let the provider pick its default."""
    if not size:
        return None
    value = size.strip().lower()
    return value if value in ALLOWED_IMAGE_SIZES else None


class ImageGenerationError(Exception):
    """An image request could not be produced; the message is safe to show."""


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    mime: str
    ext: str
    model: str
    # Provider id of the request that produced the image (AITunnel sends it in
    # the ``x-request-id`` response header, not in the body). Used to look up
    # the exact per-request cost.
    request_id: str | None = None


def generation_endpoint(base_url: str) -> str:
    """OpenAI-compatible images endpoint under a provider's base URL."""
    return f"{base_url.rstrip('/')}/images/generations"


def build_generation_payload(model: str, prompt: str, size: str | None) -> dict[str, Any]:
    """Body sent to POST {base_url}/images/generations (contract §API генерации)."""
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "n": 1,
        "response_format": "b64_json",
    }
    safe_size = normalize_image_size(size)
    if safe_size:
        payload["size"] = safe_size
    return payload


def _decode_b64_json(raw: object) -> bytes:
    if not isinstance(raw, str):
        raise ImageGenerationError("провайдер вернул пустой результат генерации")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageGenerationError("провайдер вернул повреждённые данные изображения") from exc
    if not data:
        raise ImageGenerationError("провайдер вернул пустое изображение")
    return data


async def _extract_image(
    response_json: object,
    *,
    max_bytes: int,
    download: Any | None = None,
) -> GeneratedImage:
    """Pull the generated image from a /images/generations response.

    Accepts either ``data[0].b64_json`` (preferred, no extra round-trip) or
    ``data[0].url`` (fetched by the caller through a download callback). The
    bytes never come from a user-supplied path.
    """
    if not isinstance(response_json, dict):
        raise ImageGenerationError("провайдер вернул неожиданный ответ")
    data = response_json.get("data")
    if not isinstance(data, list) or not data:
        raise ImageGenerationError("провайдер не вернул изображение")
    first = data[0]
    if not isinstance(first, dict):
        raise ImageGenerationError("провайдер вернул повреждённый ответ")
    model = str(first.get("model") or response_json.get("model") or "")

    b64 = first.get("b64_json")
    url = first.get("url")
    if isinstance(b64, str) and b64:
        img = _decode_b64_json(b64)
        return GeneratedImage(data=img, mime="image/png", ext="png", model=model)
    if isinstance(url, str) and url:
        if download is None:
            raise ImageGenerationError("провайдер не вернул изображение")
        img = await download(url, max_bytes=max_bytes)
        mime, ext = _mime_for_url(url), _ext_for_url(url)
        return GeneratedImage(data=img, mime=mime, ext=ext, model=model)
    raise ImageGenerationError("провайдер не вернул изображение (ни b64_json, ни url)")


def _mime_for_url(url: str) -> str:
    path = url.split("?", 1)[0].lower()
    if path.endswith(".jpg") or path.endswith(".jpeg"):
        return "image/jpeg"
    if path.endswith(".webp"):
        return "image/webp"
    if path.endswith(".gif"):
        return "image/gif"
    return "image/png"


def _ext_for_url(url: str) -> str:
    path = url.split("?", 1)[0].lower()
    if path.endswith(".jpg") or path.endswith(".jpeg"):
        return "jpg"
    if path.endswith(".webp"):
        return "webp"
    if path.endswith(".gif"):
        return "gif"
    return "png"


async def _download_url(
    url: str, *, max_bytes: int, transport: httpx.AsyncBaseTransport | None = None
) -> bytes:
    """Download a provider image URL safely (SSRF-hardened, streamed).

    Only ``https`` is allowed. Redirects are followed manually (max 3) and each
    hop is re-validated; the resolved host must not be a private/loopback/
    link-local/reserved address. The body is streamed and aborted once it
    exceeds ``max_bytes`` so a huge response cannot exhaust memory.
    """
    # Tests inject a MockTransport; skip DNS resolution then (no real network),
    # but still reject non-https and literal private IPs.
    resolve_dns = transport is None
    current = url
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=15.0),
            follow_redirects=False,
            headers={"User-Agent": "synchro"},
            transport=transport,
        ) as client:
            for _ in range(_MAX_REDIRECTS + 1):
                await _ensure_safe_image_url(current, resolve=resolve_dns)
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise ImageGenerationError(
                                "не удалось скачать сгенерированное изображение по ссылке"
                            )
                        current = str(response.url.join(location))
                        continue
                    if response.status_code >= 400:
                        raise ImageGenerationError(
                            "не удалось скачать сгенерированное изображение по ссылке"
                        )
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > max_bytes:
                            raise ImageGenerationError("изображение слишком большое")
                        chunks.append(chunk)
                    data = b"".join(chunks)
                    if not data:
                        raise ImageGenerationError("провайдер вернул пустое изображение")
                    return data
    except httpx.HTTPError as exc:
        logger.warning("image download network error", exc_info=True)
        raise ImageGenerationError(
            "не удалось скачать сгенерированное изображение по ссылке"
        ) from exc
    raise ImageGenerationError("слишком много перенаправлений при скачивании изображения")


_MAX_REDIRECTS = 3


def _disallowed_ip(value: str) -> bool:
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return True
    # Positive allow-list: also blocks shared CGNAT (100.64.0.0/10).
    return not addr.is_global


async def _ensure_safe_image_url(url: str, *, resolve: bool) -> None:
    """Reject non-https URLs and hosts pointing at internal addresses (SSRF)."""
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme != "https" or not host:
        raise ImageGenerationError("недопустимый адрес изображения")
    try:
        literal = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    if literal is not None:
        if _disallowed_ip(literal):
            raise ImageGenerationError("недопустимый адрес изображения")
        return
    if not resolve:
        return
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ImageGenerationError("адрес изображения не разрешается") from exc
    for info in infos:
        if _disallowed_ip(info[4][0]):
            raise ImageGenerationError("недопустимый адрес изображения")


class ImageClient:
    """Client for any OpenAI-compatible POST {base_url}/images/generations."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_seconds: float,
        max_bytes: int = DEFAULT_IMAGE_MAX_BYTES,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=15.0)
        self._max_bytes = max_bytes
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def _download(self, url: str, *, max_bytes: int) -> bytes:
        return await _download_url(url, max_bytes=max_bytes, transport=self._transport)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        try:
            async with self._client() as client:
                return await client.post(
                    generation_endpoint(self._base_url),
                    headers=self._headers(),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            logger.warning("image provider network error", exc_info=True)
            raise ImageGenerationError("провайдер изображений недоступен") from exc

    async def generate(self, model: str, prompt: str, size: str | None = None) -> GeneratedImage:
        if not self._base_url:
            raise ImageGenerationError("провайдер изображений не настроен (нет base URL)")
        size = normalize_image_size(size)
        response = await self._post(build_generation_payload(model, prompt, size))
        if response.status_code >= 400 and size is not None:
            # Some models reject specific size params; retry once with the
            # provider's default size instead of failing the whole request.
            logger.warning("image provider rejected size=%s; retrying without size", size)
            response = await self._post(build_generation_payload(model, prompt, None))

        if response.status_code >= 400:
            raise ImageGenerationError(
                f"провайдер изображений вернул ошибку: "
                f"{provider_http_error(response.status_code, response.text)}"
            )

        try:
            body = response.json()
        except ValueError as exc:
            logger.warning("image provider returned non-JSON response", exc_info=True)
            raise ImageGenerationError("провайдер изображений вернул неожиданный ответ") from exc

        image = await _extract_image(body, max_bytes=self._max_bytes, download=self._download)
        if len(image.data) > self._max_bytes:
            raise ImageGenerationError("сгенерированное изображение превышает лимит размера")
        # The provider may echo a model id different from the one requested.
        # AITunnel identifies the request via the ``x-request-id`` response
        # header (there is no id in the body) — carry it for exact-cost lookup.
        return GeneratedImage(
            data=image.data,
            mime=image.mime,
            ext=image.ext,
            model=image.model or model,
            request_id=response.headers.get("x-request-id"),
        )


def image_profile_base(settings: Settings, profile: object | None) -> tuple[str, str]:
    """Return (base_url, api_key) for an image request from a resolved profile.

    Falls back to the global provider settings for project-less/global chats.
    """
    if profile is not None:
        base_url = (getattr(profile, "base_url", None) or "").strip().rstrip("/")
        api_key = _decrypted_api_key(settings, profile)
    else:
        base_url = (settings.ai_base_url or settings.resolved_ai_base_url).strip().rstrip("/")
        api_key = settings.ai_api_key_value
    return base_url, api_key


def _discovered_image_price(profile: object | None, model_id: str) -> float | None:
    """Per-image RUB price from the profile's discovered models (category 'images').

    Mirrors the ``price_from`` priority used by ``/image-models``: the discovered
    snapshot of an image model carries its provider-returned per-image price, which
    is the most accurate source for metering. Returns None when unknown.
    """
    for entry in getattr(profile, "discovered_models", None) or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("id") != model_id or entry.get("category") != "images":
            continue
        value = entry.get("price_from")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            continue
        return float(value)
    return None


def _settings_image_price(settings: Settings, model_id: str) -> float | None:
    """Per-image RUB price from ``settings.ai_prices[model][0]``.

    By convention (config.py) the FIRST element is the RUB price for ONE image;
    the second element is ignored.
    """
    price = settings.ai_prices.get(model_id)
    if not price:
        return None
    try:
        value = float(price[0])
    except (TypeError, ValueError, IndexError):
        return None
    return value if value > 0 else None


async def _aitunnel_image_price(
    settings: Settings, profile: object | None, model_id: str
) -> float | None:
    """Best-effort AITunnel public-catalog per-image price, only for AITunnel hosts."""
    base_url = (getattr(profile, "base_url", None) or "").strip() if profile is not None else ""
    if not base_url:
        base_url = settings.resolved_ai_base_url or ""
    if not _is_aitunnel(base_url):
        return None
    prices = await fetch_aitunnel_image_prices()
    value = prices.get(model_id)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


async def _aitunnel_image_price_range_avg(
    settings: Settings, profile: object | None, model_id: str
) -> float | None:
    """Average of the AITunnel catalog's per-image price range, only for AITunnel hosts.

    Returns ``(min_price_per_image + max_price_per_image) / 2`` so platform-key
    metering uses the catalog's real mid-range price, not just the minimum.
    """
    base_url = (getattr(profile, "base_url", None) or "").strip() if profile is not None else ""
    if not base_url:
        base_url = settings.resolved_ai_base_url or ""
    if not _is_aitunnel(base_url):
        return None
    ranges = await fetch_aitunnel_image_price_ranges()
    pair = ranges.get(model_id)
    if not pair:
        return None
    lo, hi = pair
    if lo is None or hi is None:
        return None
    return (lo + hi) / 2


async def _platform_image_price(
    settings: Settings, platform_provider: object, model_id: str
) -> float | None:
    """Per-image RUB price x markup for a platform-key image generation.

    Base price = catalog mid-range average (AITunnel) -> settings ``ai_prices``
    -> catalog minimum; then multiplied by ``price_markup`` so platform image
    usage never goes below the provider's real cost.
    """
    base = await _aitunnel_image_price_range_avg(settings, platform_provider, model_id)
    if base is None:
        base = _settings_image_price(settings, model_id)
    if base is None:
        base = await _aitunnel_image_price(settings, platform_provider, model_id)
    if base is None:
        return None
    return round(base * settings.price_markup, 6)


async def _record_image_usage(
    session,
    settings: Settings,
    profile: object | None,
    conversation: Conversation,
    used_model: str,
    platform_provider: object | None = None,
    exact_cost_rub: float | None = None,
) -> None:
    """Best-effort cost metering for one generated image (never raises).

    Metering must never break generation: the price lookup degrades to 0 on any
    missing source and the row is inserted under its own savepoint, so a bad
    ledger write rolls back without disturbing the outer transaction. Committing
    here is safe because callers either own a fresh session or keep their own
    subsequent commits (the same pattern as the TTS/STT ``_meter`` helpers).

    Price priority for a user's OWN profile (BYOK, informational, no markup):
    discovered ``price_from`` -> ``settings.ai_prices[model][0]`` -> AITunnel
    public catalog ``min_price_per_image`` -> 0. For a PLATFORM-key generation
    (managed/trial) the base price is the catalog's average range and every
    value is multiplied by ``settings.price_markup`` so platform usage never
    goes below the provider's real cost. The provider's ACTUAL per-request cost
    (``exact_cost_rub``) is authoritative and bypasses the table, but for a
    platform key it is charged at cost x markup so the exact path never loses
    the platform markup (BUG-025).
    """
    user_id = getattr(conversation, "user_id", None)
    if session is None or user_id is None:
        return
    try:
        if exact_cost_rub is not None:
            # The provider's ACTUAL per-request cost is authoritative and
            # overrides the token x price estimate; a platform key still pays
            # the markup so we never undercharge managed/trial users (BUG-025).
            price = (
                round(exact_cost_rub * settings.price_markup, 6)
                if platform_provider is not None
                else exact_cost_rub
            )
        elif platform_provider is not None:
            price = await _platform_image_price(settings, platform_provider, used_model)
        else:
            price = _discovered_image_price(profile, used_model)
            if price is None:
                price = _settings_image_price(settings, used_model)
            if price is None:
                price = await _aitunnel_image_price(settings, profile, used_model)
        provider = (
            getattr(platform_provider, "kind", None)
            if platform_provider is not None
            else getattr(profile, "kind", None)
        )
        async with session.begin_nested():
            session.add(
                ImageUsage(
                    user_id=user_id,
                    conversation_id=conversation.id,
                    provider=provider,
                    model=used_model,
                    images=1,
                    cost_rub=Decimal(str(price if price is not None else 0.0)),
                )
            )
        await session.commit()
    except Exception:  # noqa: BLE001 - metering failure must not break generation
        logger.warning("image usage metering failed", exc_info=True)


async def generate_image_for_conversation(
    session,
    settings: Settings,
    conversation: Conversation,
    *,
    prompt: str,
    size: str | None = None,
    model: str | None = None,
    max_bytes: int = DEFAULT_IMAGE_MAX_BYTES,
) -> GeneratedImage:
    """Generate an image for a conversation using its resolved provider profile."""
    # Resolve the provider profile once: it supplies both the image model default
    # and the endpoint/credentials.
    profile = (
        await resolve_conversation_profile(session, conversation) if session is not None else None
    )
    # Resolve the channel owner once: the account-level default image model
    # applies whether or not the user has an own profile. The platform provider
    # (managed/trial, no own profile) is only resolved in that profile-less case.
    owner = None
    if session is not None:
        user_id = getattr(conversation, "user_id", None)
        owner = await session.get(User, user_id) if user_id is not None else None
    platform_provider = None
    if profile is None and owner is not None:
        platform_provider = await resolve_platform_provider_for_user(session, owner)

    # Model resolution priority:
    #   explicit `model` arg -> conversation.image_model
    #   -> resolved provider profile's default_image_model
    #   -> account (user) default_image_model
    #   -> platform provider's default_image_model (managed/trial, no profile)
    #   -> settings.default_image_model.
    target_model = model or conversation.image_model
    if not target_model and profile is not None:
        target_model = getattr(profile, "default_image_model", None)
    if not target_model and owner is not None:
        target_model = getattr(owner, "default_image_model", None)
    if not target_model and platform_provider is not None:
        target_model = platform_provider.default_image_model
    target_model = target_model or settings.default_image_model
    if not target_model:
        raise ImageGenerationError(
            "модель изображений не выбрана: укажите model, image_model чата, "
            "default_image_model профиля/аккаунта или SYNCHRO_DEFAULT_IMAGE_MODEL"
        )
    base_url, api_key = image_profile_base(settings, profile)
    # Use the assigned platform provider's base URL and key rather than the
    # global provider for a managed/trial user without an own profile.
    platform_used = False
    if platform_provider is not None:
        platform_config = provider_config_from_platform(settings, platform_provider)
        if platform_config.base_url:
            base_url = platform_config.base_url
            api_key = platform_config.api_key or ""
            platform_used = True
    # A non-owner with neither an own profile nor a platform provider must not
    # silently fall back to the global `.env` provider (only the owner may).
    # Surface a clear error instead of using the shared global key.
    if profile is None and owner is not None and not owner.is_owner and not platform_used:
        raise ImageGenerationError(NO_PROVIDER_CONFIGURED_MESSAGE)
    if not base_url:
        raise ImageGenerationError("генерация изображений не настроена: нет base URL провайдера")
    client = ImageClient(
        api_key=api_key,
        base_url=base_url,
        timeout_seconds=settings.ai_request_timeout_seconds,
        max_bytes=max_bytes,
    )
    image = await client.generate(target_model, prompt, size)
    # The provider may echo a model id different from the one requested; record
    # that echo (falling back to the requested model) in the usage ledger.
    used_model = image.model or target_model
    # For AITunnel hosts we can read the provider's ACTUAL per-request cost via
    # the request id and record it as the authoritative ImageUsage.cost_rub,
    # overriding the estimate. Best-effort: a lookup failure keeps the estimate.
    exact_cost = None
    if settings.exact_provider_cost and image.request_id:
        exact_cost = await fetch_aitunnel_request_cost_rub(base_url, api_key, image.request_id)
    await _record_image_usage(
        session,
        settings,
        profile,
        conversation,
        used_model,
        platform_provider=platform_provider if platform_used else None,
        exact_cost_rub=exact_cost,
    )
    return image
