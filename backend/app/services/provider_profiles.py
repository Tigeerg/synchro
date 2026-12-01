from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import SecretsNotConfigured, encrypt_secret, secret_hint
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.schemas.provider_profiles import (
    ProviderProfileCreate,
    ProviderProfileRead,
    ProviderProfileUpdate,
)
from app.services.errors import (
    ConflictError,
    NotFoundError,
    SecretsUnavailableError,
    ValidationError,
)


def profile_to_read(profile: ProviderProfile) -> ProviderProfileRead:
    return ProviderProfileRead(
        id=profile.id,
        name=profile.name,
        kind=profile.kind,
        base_url=profile.base_url,
        has_key=bool(profile.api_key_encrypted),
        api_key_hint=profile.api_key_hint,
        has_proxy=bool(profile.proxy_url_encrypted),
        proxy_url_hint=profile.proxy_url_hint,
        rub_per_usd=profile.rub_per_usd,
        models=list(profile.models),
        image_models=list(profile.image_models or []),
        video_models=list(profile.video_models or []),
        speech_models=list(profile.speech_models or []),
        model_providers=dict(profile.model_providers or {}),
        default_model=profile.default_model,
        default_image_model=profile.default_image_model,
        default_video_model=profile.default_video_model,
        default_audio_model=profile.default_audio_model,
        prices={
            model: (float(pair[0]), float(pair[1]))
            for model, pair in (profile.prices or {}).items()
        },
        model_context_windows=dict(profile.model_context_windows or {}),
        enabled=profile.enabled,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def _clean_models(models: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in models:
        value = raw.strip()
        if value and value not in cleaned:
            cleaned.append(value)
    if not cleaned:
        raise ValidationError("models must contain at least one model")
    return cleaned


def _clean_category_models(raw: list[str] | None) -> list[str]:
    """Dedup and trim a per-category model id list.

    Unlike ``_clean_models`` an empty list is valid: the category selection is
    optional and falls back to the catalog when unset.
    """
    cleaned: list[str] = []
    for value in raw or []:
        item = str(value).strip()
        if item and item not in cleaned:
            cleaned.append(item)
    return cleaned


def _clean_model_providers(raw: dict[str, str] | None, models: list[str]) -> dict[str, str]:
    allowed = set(models)
    cleaned: dict[str, str] = {}
    for raw_model, raw_provider in (raw or {}).items():
        model = str(raw_model).strip()
        provider = str(raw_provider).strip()
        if model in allowed and provider:
            cleaned[model] = provider[:64]
    return cleaned


def _clean_prices(prices: dict[str, tuple[float, float]]) -> dict[str, list[float]]:
    cleaned: dict[str, list[float]] = {}
    for raw_model, pair in prices.items():
        model = str(raw_model).strip()
        if not model:
            raise ValidationError("price model id cannot be empty")
        try:
            input_price = float(pair[0])
            output_price = float(pair[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise ValidationError(
                "prices must map a model to [input, output] in RUB per 1M tokens"
            ) from exc
        if not (math.isfinite(input_price) and math.isfinite(output_price)):
            raise ValidationError("prices must be finite numbers")
        if input_price < 0 or output_price < 0:
            raise ValidationError("prices cannot be negative")
        cleaned[model] = [input_price, output_price]
    return cleaned


def _clean_context_windows(raw: dict[str, int] | None, models: list[str]) -> dict[str, int]:
    """Keep only known-model window entries that are positive finite ints."""
    allowed = set(models)
    cleaned: dict[str, int] = {}
    for raw_model, raw_size in (raw or {}).items():
        model = str(raw_model).strip()
        if model not in allowed:
            continue
        try:
            size = int(raw_size)
        except (TypeError, ValueError):
            raise ValidationError(
                "model_context_windows must map a known model to a positive token count"
            ) from None
        if size <= 0:
            raise ValidationError("model_context_windows values must be positive")
        cleaned[model] = size
    return cleaned


def normalize_base_url(kind: str, base_url: str | None) -> str | None:
    value = (base_url or "").strip()
    if value:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValidationError("base_url must be a valid http(s) URL with a host")
    value = value.rstrip("/")
    if kind == "openai_compatible" and not value:
        raise ValidationError("base_url is required for openai_compatible")
    return value or None


def _validate_default_model(default_model: str, models: list[str]) -> str:
    value = default_model.strip()
    if not value:
        raise ValidationError("default_model is required")
    if value not in models:
        raise ValidationError(f"default_model must be one of the configured models: {value}")
    return value


def _clean_category_default(value: str | None, pool: list[str], category: str) -> str | None:
    """Trim and validate an optional per-category default model id.

    Mirrors ``_validate_default_model`` but the category defaults are optional:
    ``None`` clears the default, and any non-null value must belong to the
    profile's pool for that category (image/video/speech).
    """
    if value is None:
        return None
    item = str(value).strip()
    if not item:
        raise ValidationError(f"default_{category}_model cannot be empty")
    if item not in pool:
        raise ValidationError(
            f"default_{category}_model must be one of the configured {category} models: {item}"
        )
    return item


def _encrypt_api_key(settings: Settings, value: str) -> str:
    try:
        return encrypt_secret(value, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise SecretsUnavailableError(str(exc)) from exc


def _encrypt_proxy(settings: Settings, value: str) -> str:
    """Fernet-encrypt a per-provider proxy URL (same storage as the API key)."""
    try:
        return encrypt_secret(value, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise SecretsUnavailableError(str(exc)) from exc


async def find_profile(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile_id: uuid.UUID | None,
    *,
    enabled_only: bool = False,
) -> ProviderProfile | None:
    if profile_id is None:
        return None
    conditions = [ProviderProfile.id == profile_id, ProviderProfile.user_id == user_id]
    if enabled_only:
        conditions.append(ProviderProfile.enabled.is_(True))
    return await session.scalar(select(ProviderProfile).where(*conditions))


async def get_owned_profile(
    session: AsyncSession, user: User, profile_id: uuid.UUID
) -> ProviderProfile:
    profile = await find_profile(session, user.id, profile_id)
    if profile is None:
        raise NotFoundError("provider profile not found")
    return profile


async def _ensure_name_available(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    *,
    exclude_id: uuid.UUID | None = None,
) -> None:
    conditions = [ProviderProfile.user_id == user_id, ProviderProfile.name == name]
    if exclude_id is not None:
        conditions.append(ProviderProfile.id != exclude_id)
    existing = await session.scalar(select(ProviderProfile.id).where(*conditions))
    if existing is not None:
        raise ConflictError("provider profile name already exists")


async def list_profiles(session: AsyncSession, user: User) -> list[ProviderProfileRead]:
    profiles = await session.scalars(
        select(ProviderProfile)
        .where(ProviderProfile.user_id == user.id)
        .order_by(ProviderProfile.created_at.asc(), ProviderProfile.name.asc())
    )
    return [profile_to_read(profile) for profile in profiles]


async def read_profile(
    session: AsyncSession, user: User, profile_id: uuid.UUID
) -> ProviderProfileRead:
    return profile_to_read(await get_owned_profile(session, user, profile_id))


async def create_profile(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: ProviderProfileCreate,
) -> ProviderProfileRead:
    name = payload.name.strip()
    await _ensure_name_available(session, user.id, name)

    kind = payload.kind
    base_url = normalize_base_url(kind, payload.base_url)
    models = _clean_models(payload.models)
    image_models = _clean_category_models(payload.image_models)
    video_models = _clean_category_models(payload.video_models)
    speech_models = _clean_category_models(payload.speech_models)
    model_providers = _clean_model_providers(payload.model_providers, models)
    default_model = _validate_default_model(payload.default_model, models)
    default_image_model = _clean_category_default(
        payload.default_image_model, image_models, "image"
    )
    default_video_model = _clean_category_default(
        payload.default_video_model, video_models, "video"
    )
    default_audio_model = _clean_category_default(
        payload.default_audio_model, speech_models, "audio"
    )
    prices = _clean_prices(payload.prices)
    context_windows = _clean_context_windows(payload.model_context_windows, models)

    api_key = (payload.api_key or "").strip()
    encrypted: str | None = None
    hint: str | None = None
    if not api_key:
        raise ValidationError("api_key is required for this provider kind")
    if api_key:
        try:
            encrypted = _encrypt_api_key(settings, api_key)
            hint = secret_hint(api_key)
        except SecretsUnavailableError:
            raise

    proxy_url = (payload.proxy_url or "").strip() if payload.proxy_url is not None else ""
    proxy_encrypted: str | None = None
    proxy_hint: str | None = None
    if proxy_url:
        try:
            proxy_encrypted = _encrypt_proxy(settings, proxy_url)
            proxy_hint = secret_hint(proxy_url)
        except SecretsUnavailableError:
            raise

    profile = ProviderProfile(
        user_id=user.id,
        name=name,
        kind=kind,
        base_url=base_url,
        api_key_encrypted=encrypted,
        api_key_hint=hint,
        proxy_url_encrypted=proxy_encrypted,
        proxy_url_hint=proxy_hint,
        rub_per_usd=payload.rub_per_usd,
        models=models,
        image_models=image_models,
        video_models=video_models,
        speech_models=speech_models,
        model_providers=model_providers,
        default_model=default_model,
        default_image_model=default_image_model,
        default_video_model=default_video_model,
        default_audio_model=default_audio_model,
        prices=prices,
        model_context_windows=context_windows,
        enabled=payload.enabled,
    )
    session.add(profile)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("provider profile name already exists") from exc
    await session.refresh(profile)
    return profile_to_read(profile)


async def update_profile(
    session: AsyncSession,
    settings: Settings,
    user: User,
    profile_id: uuid.UUID,
    payload: ProviderProfileUpdate,
) -> ProviderProfileRead:
    profile = await get_owned_profile(session, user, profile_id)
    data = payload.model_dump(exclude_unset=True)

    if "name" in data:
        if data["name"] is None:
            raise ValidationError("name cannot be null")
        name = data["name"]
        if name != profile.name:
            await _ensure_name_available(session, user.id, name, exclude_id=profile.id)
    else:
        name = profile.name

    if "kind" in data:
        if data["kind"] is None:
            raise ValidationError("kind cannot be null")
        kind = data["kind"]
    else:
        kind = profile.kind

    base_source = data["base_url"] if "base_url" in data else profile.base_url
    base_url = normalize_base_url(kind, base_source)

    if "models" in data:
        if data["models"] is None:
            raise ValidationError("models cannot be null")
        models = _clean_models(data["models"])
    else:
        models = list(profile.models)

    if "image_models" in data:
        image_models = _clean_category_models(data["image_models"])
    else:
        image_models = list(profile.image_models or [])

    if "video_models" in data:
        video_models = _clean_category_models(data["video_models"])
    else:
        video_models = list(profile.video_models or [])

    if "speech_models" in data:
        speech_models = _clean_category_models(data["speech_models"])
    else:
        speech_models = list(profile.speech_models or [])

    if "default_model" in data:
        if data["default_model"] is None:
            raise ValidationError("default_model cannot be null")
        default_model = _validate_default_model(data["default_model"], models)
    else:
        default_model = _validate_default_model(profile.default_model, models)

    if "default_image_model" in data:
        default_image_model = _clean_category_default(
            data["default_image_model"], image_models, "image"
        )
    else:
        default_image_model = _clean_category_default(
            profile.default_image_model, image_models, "image"
        )

    if "default_video_model" in data:
        default_video_model = _clean_category_default(
            data["default_video_model"], video_models, "video"
        )
    else:
        default_video_model = _clean_category_default(
            profile.default_video_model, video_models, "video"
        )

    if "default_audio_model" in data:
        default_audio_model = _clean_category_default(
            data["default_audio_model"], speech_models, "audio"
        )
    else:
        default_audio_model = _clean_category_default(
            profile.default_audio_model, speech_models, "audio"
        )

    if "model_providers" in data:
        model_providers = _clean_model_providers(data["model_providers"], models)
    else:
        model_providers = _clean_model_providers(profile.model_providers, models)

    if "prices" in data:
        prices = _clean_prices(data["prices"] or {})
    else:
        prices = dict(profile.prices or {})

    if "model_context_windows" in data:
        context_windows = _clean_context_windows(data["model_context_windows"] or {}, models)
    else:
        context_windows = dict(profile.model_context_windows or {})

    encrypted = profile.api_key_encrypted
    hint = profile.api_key_hint
    if "api_key" in data:
        api_key = (data["api_key"] or "").strip()
        if api_key:
            try:
                encrypted = _encrypt_api_key(settings, api_key)
                hint = secret_hint(api_key)
            except SecretsUnavailableError:
                raise
        else:
            raise ValidationError("api_key cannot be cleared for this provider kind")
    elif not encrypted:
        raise ValidationError("api_key is required for this provider kind")

    proxy_encrypted = profile.proxy_url_encrypted
    proxy_hint = profile.proxy_url_hint
    if "proxy_url" in data:
        proxy_raw = (data["proxy_url"] or "").strip()
        if proxy_raw:
            try:
                proxy_encrypted = _encrypt_proxy(settings, proxy_raw)
                proxy_hint = secret_hint(proxy_raw)
            except SecretsUnavailableError:
                raise
        else:
            # Empty string clears the proxy egress (unlike api_key, which is
            # mandatory; a provider works fine without a proxy).
            proxy_encrypted = None
            proxy_hint = None

    profile.name = name
    profile.kind = kind
    profile.base_url = base_url
    profile.api_key_encrypted = encrypted
    profile.api_key_hint = hint
    profile.proxy_url_encrypted = proxy_encrypted
    profile.proxy_url_hint = proxy_hint
    profile.models = models
    profile.image_models = image_models
    profile.video_models = video_models
    profile.speech_models = speech_models
    profile.model_providers = model_providers
    profile.default_model = default_model
    profile.default_image_model = default_image_model
    profile.default_video_model = default_video_model
    profile.default_audio_model = default_audio_model
    profile.prices = prices
    if "rub_per_usd" in data:
        profile.rub_per_usd = data["rub_per_usd"]
    profile.model_context_windows = context_windows
    if data.get("enabled") is not None:
        profile.enabled = bool(data["enabled"])
    profile.updated_at = datetime.now(UTC)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("provider profile name already exists") from exc
    await session.refresh(profile)
    return profile_to_read(profile)


async def delete_profile(session: AsyncSession, user: User, profile_id: uuid.UUID) -> None:
    profile = await get_owned_profile(session, user, profile_id)
    await session.delete(profile)
    await session.commit()
