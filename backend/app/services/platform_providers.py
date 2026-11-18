from __future__ import annotations

import math
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import (
    SecretDecryptionError,
    SecretsNotConfigured,
    decrypt_secret,
    encrypt_secret,
    secret_hint,
)
from app.models.platform_provider import PlatformProvider
from app.models.user import User
from app.schemas.platform_providers import (
    PlatformProviderCreate,
    PlatformProviderRead,
    PlatformProviderUpdate,
)
from app.services.ai.factory import ProviderConfig
from app.services.errors import NotFoundError, SecretsUnavailableError, ValidationError
from app.services.provider_profiles import normalize_base_url


def platform_provider_to_read(provider: PlatformProvider) -> PlatformProviderRead:
    """Serialize a platform provider, exposing only key metadata (never plaintext)."""
    return PlatformProviderRead(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        base_url=provider.base_url,
        has_key=bool(provider.api_key_encrypted),
        api_key_hint=provider.api_key_hint,
        models=list(provider.models),
        image_models=list(provider.image_models or []),
        video_models=list(provider.video_models or []),
        speech_models=list(provider.speech_models or []),
        default_model=provider.default_model or "",
        default_image_model=provider.default_image_model,
        default_video_model=provider.default_video_model,
        default_audio_model=provider.default_audio_model,
        prices={
            model: [float(pair[0]), float(pair[1])]
            for model, pair in (provider.prices or {}).items()
        },
        enabled=provider.enabled,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


def _clean_models(models: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in models:
        value = raw.strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def _clean_default_model(default_model: str, models: list[str]) -> str:
    value = default_model.strip()
    if not value:
        return ""
    if models and value not in models:
        raise ValidationError(f"default_model must be one of the configured models: {value}")
    return value


def _clean_category_models(raw: list[str] | None) -> list[str]:
    """Dedup and trim a per-category model id list (mirrors provider profiles).

    An empty list is valid: the category selection is optional and falls back
    to the catalog when unset.
    """
    cleaned: list[str] = []
    for value in raw or []:
        item = str(value).strip()
        if item and item not in cleaned:
            cleaned.append(item)
    return cleaned


def _clean_category_default(value: str | None, pool: list[str], category: str) -> str | None:
    """Trim and validate an optional per-category default model id.

    Mirrors the provider-profile rule: ``None`` clears the default and any
    non-null value must belong to the provider's pool for that category.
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


def _clean_prices(prices: dict[str, list[float]]) -> dict[str, list[float]]:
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


def _encrypt_api_key(settings: Settings, value: str) -> str:
    try:
        return encrypt_secret(value, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise SecretsUnavailableError(str(exc)) from exc


async def effective_platform_provider(
    session: AsyncSession,
) -> PlatformProvider | None:
    """Return the first ENABLED platform provider (created_at asc, name asc), or None.

    This is the single source of truth for "which platform provider is actually
    serving today": health payloads and the admin server-settings screen expose
    its kind/model rather than the environment fallback. Enabling/disabling a
    provider via ``PATCH`` therefore immediately flips the reported provider.
    Only metadata is read here — the encrypted key is never touched.
    """
    return await session.scalar(
        select(PlatformProvider)
        .where(PlatformProvider.enabled.is_(True))
        .order_by(
            PlatformProvider.created_at.asc(),
            PlatformProvider.name.asc(),
        )
    )


async def list_platform_providers(
    session: AsyncSession,
) -> list[PlatformProviderRead]:
    providers = await session.scalars(
        select(PlatformProvider).order_by(
            PlatformProvider.created_at.asc(), PlatformProvider.name.asc()
        )
    )
    provider_list = list(providers)
    reads = [platform_provider_to_read(provider) for provider in provider_list]

    # Usage overview per key: how many accounts are assigned to it and their
    # cumulative spend (Step 2.10.2). Computed in one grouped query.
    if provider_list:
        usage_rows = await session.execute(
            select(
                User.platform_provider_id,
                func.count(User.id),
                func.coalesce(func.sum(User.total_cost_rub), 0),
            )
            .where(User.platform_provider_id.is_not(None))
            .group_by(User.platform_provider_id)
        )
        by_id = {row[0]: (int(row[1]), float(row[2])) for row in usage_rows}
        for read in reads:
            count, spent = by_id.get(read.id, (0, 0.0))
            read.assigned_users = count
            read.spent_rub = spent
    return reads


async def get_platform_provider(session: AsyncSession, provider_id: uuid.UUID) -> PlatformProvider:
    provider = await session.get(PlatformProvider, provider_id)
    if provider is None:
        raise NotFoundError("platform provider not found")
    return provider


async def create_platform_provider(
    session: AsyncSession,
    settings: Settings,
    payload: PlatformProviderCreate,
) -> PlatformProviderRead:
    name = payload.name.strip()
    kind = payload.kind
    base_url = normalize_base_url(kind, payload.base_url)
    models = _clean_models(payload.models)
    default_model = _clean_default_model(payload.default_model, models)
    image_models = _clean_category_models(payload.image_models)
    video_models = _clean_category_models(payload.video_models)
    speech_models = _clean_category_models(payload.speech_models)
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

    api_key = payload.api_key
    encrypted = _encrypt_api_key(settings, api_key)
    hint = secret_hint(api_key)

    provider = PlatformProvider(
        name=name,
        kind=kind,
        base_url=base_url,
        api_key_encrypted=encrypted,
        api_key_hint=hint,
        models=models,
        default_model=default_model,
        image_models=image_models,
        video_models=video_models,
        speech_models=speech_models,
        default_image_model=default_image_model,
        default_video_model=default_video_model,
        default_audio_model=default_audio_model,
        prices=prices,
        enabled=payload.enabled,
    )
    session.add(provider)
    await session.commit()
    await session.refresh(provider)
    return platform_provider_to_read(provider)


async def update_platform_provider(
    session: AsyncSession,
    settings: Settings,
    provider_id: uuid.UUID,
    payload: PlatformProviderUpdate,
) -> PlatformProviderRead:
    provider = await get_platform_provider(session, provider_id)
    data = payload.model_dump(exclude_unset=True)

    if "name" in data:
        if data["name"] is None:
            raise ValidationError("name cannot be null")
        provider.name = data["name"].strip()

    if "kind" in data:
        if data["kind"] is None:
            raise ValidationError("kind cannot be null")
        provider.kind = data["kind"]

    base_source = data["base_url"] if "base_url" in data else provider.base_url
    provider.base_url = normalize_base_url(provider.kind, base_source)

    if "models" in data:
        if data["models"] is None:
            raise ValidationError("models cannot be null")
        provider.models = _clean_models(data["models"])
    models = list(provider.models)

    if "default_model" in data:
        if data["default_model"] is None:
            raise ValidationError("default_model cannot be null")
        provider.default_model = _clean_default_model(data["default_model"], models)
    else:
        provider.default_model = _clean_default_model(provider.default_model, models)

    if "image_models" in data:
        if data["image_models"] is None:
            raise ValidationError("image_models cannot be null")
        provider.image_models = _clean_category_models(data["image_models"])
    image_models = list(provider.image_models or [])
    if "video_models" in data:
        if data["video_models"] is None:
            raise ValidationError("video_models cannot be null")
        provider.video_models = _clean_category_models(data["video_models"])
    video_models = list(provider.video_models or [])
    if "speech_models" in data:
        if data["speech_models"] is None:
            raise ValidationError("speech_models cannot be null")
        provider.speech_models = _clean_category_models(data["speech_models"])
    speech_models = list(provider.speech_models or [])

    if "default_image_model" in data:
        provider.default_image_model = _clean_category_default(
            data["default_image_model"], image_models, "image"
        )
    else:
        provider.default_image_model = _clean_category_default(
            provider.default_image_model, image_models, "image"
        )
    if "default_video_model" in data:
        provider.default_video_model = _clean_category_default(
            data["default_video_model"], video_models, "video"
        )
    else:
        provider.default_video_model = _clean_category_default(
            provider.default_video_model, video_models, "video"
        )
    if "default_audio_model" in data:
        provider.default_audio_model = _clean_category_default(
            data["default_audio_model"], speech_models, "audio"
        )
    else:
        provider.default_audio_model = _clean_category_default(
            provider.default_audio_model, speech_models, "audio"
        )

    if "prices" in data:
        provider.prices = _clean_prices(data["prices"] or {})

    # An omitted or empty api_key keeps the currently stored (encrypted) key.
    if "api_key" in data and data["api_key"]:
        api_key = data["api_key"]
        provider.api_key_encrypted = _encrypt_api_key(settings, api_key)
        provider.api_key_hint = secret_hint(api_key)

    if data.get("enabled") is not None:
        provider.enabled = bool(data["enabled"])

    await session.commit()
    await session.refresh(provider)
    return platform_provider_to_read(provider)


async def delete_platform_provider(session: AsyncSession, provider_id: uuid.UUID) -> None:
    provider = await get_platform_provider(session, provider_id)
    await session.delete(provider)
    await session.commit()


async def resolve_platform_provider_for_user(
    session: AsyncSession, user: User
) -> PlatformProvider | None:
    """Return the user's assigned, enabled platform provider, or ``None``.

    Only ``managed`` and ``trial`` accounts are served on a platform key (Step
    -2.10.2 §3). A missing assignment, a deleted provider or a disabled provider
    all return ``None`` so the caller falls back to the global environment. The
    plaintext key is never returned here — only the encrypted row.
    """
    if user.tier not in {"managed", "trial"} or user.platform_provider_id is None:
        return None
    provider = await session.get(PlatformProvider, user.platform_provider_id)
    if provider is None or not provider.enabled:
        return None
    return provider


def _decrypted_platform_api_key(settings: Settings, provider: PlatformProvider) -> str:
    """Decrypt a platform provider's key, mirroring profile decryption.

    Failure to decrypt raises instead of silently falling back, because using
    another provider would hide a broken master key (same rule as user profiles).
    """
    if not provider.api_key_encrypted:
        return ""
    try:
        return decrypt_secret(provider.api_key_encrypted, settings.secrets_key)
    except SecretsNotConfigured as exc:
        # Local import to avoid a `provider_resolution -> platform_providers`
        # import cycle on the error path only.
        from app.services.provider_resolution import ProviderConfigurationError

        raise ProviderConfigurationError(
            "SYNCHRO_SECRETS_KEY is not configured; cannot decrypt the platform provider API key"
        ) from exc
    except SecretDecryptionError as exc:
        from app.services.provider_resolution import ProviderConfigurationError

        raise ProviderConfigurationError(
            "stored platform provider API key cannot be decrypted; check SYNCHRO_SECRETS_KEY"
        ) from exc


def provider_config_from_platform(settings: Settings, provider: PlatformProvider) -> ProviderConfig:
    """Build a :class:`ProviderConfig` from a platform provider, mirroring
    ``provider_config_from_profile`` so managed/trial users run on the platform
    key with the platform's models and defaults."""
    return ProviderConfig(
        kind=provider.kind,
        base_url=provider.base_url,
        api_key=_decrypted_platform_api_key(settings, provider),
        models=list(provider.models),
        default_model=provider.default_model,
        prices=dict(provider.prices or {}),
    )


def _apply_prices(
    config: ProviderConfig,
    prices: dict[str, list[float]],
    charge_markup: float = 1.0,
) -> ProviderConfig:
    """Return ``config`` with an explicit ``prices`` table (markup-adjusted)."""
    return ProviderConfig(
        kind=config.kind,
        base_url=config.base_url,
        api_key=config.api_key,
        models=config.models,
        default_model=config.default_model,
        prices=prices,
        charge_markup=charge_markup,
    )
