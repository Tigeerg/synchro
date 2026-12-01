from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import SecretDecryptionError, SecretsNotConfigured, decrypt_secret
from app.models.chat import Conversation
from app.models.project import Project
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.services.ai.base import ChatProvider, ProviderError
from app.services.ai.factory import ProviderConfig, create_provider
from app.services.errors import ServiceError
from app.services.provider_models import _is_aitunnel, fetch_aitunnel_catalog_index
from app.services.provider_profiles import find_profile


class ProviderConfigurationError(ProviderError, ServiceError):
    """A selected profile cannot be used, so silently falling back is unsafe."""

    status_code = 422
    code = "provider_configuration_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# Shown to a non-owner with neither an own provider profile nor an assigned
# platform provider. The global `.env` provider is reserved for the owner only.
NO_PROVIDER_CONFIGURED_MESSAGE = (
    "API не настроен: добавьте свой ключ провайдера или обратитесь к администратору"
)


@dataclass(frozen=True)
class ResolvedProvider:
    provider: ChatProvider
    config: ProviderConfig | None
    profile: ProviderProfile | None

    @property
    def allowed_models(self) -> list[str] | None:
        return list(self.config.models) if self.config is not None else None

    @property
    def default_model(self) -> str | None:
        return self.config.default_model if self.config is not None else None


def _decrypted_api_key(settings: Settings, profile: ProviderProfile) -> str:
    if not profile.api_key_encrypted:
        return ""
    try:
        return decrypt_secret(profile.api_key_encrypted, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise ProviderConfigurationError(
            "SYNCHRO_SECRETS_KEY is not configured; cannot decrypt the provider API key"
        ) from exc
    except SecretDecryptionError as exc:
        raise ProviderConfigurationError(
            "stored provider API key cannot be decrypted; check SYNCHRO_SECRETS_KEY"
        ) from exc


def _decrypted_proxy(settings: Settings, profile: ProviderProfile) -> str | None:
    """Decrypt the per-provider proxy URL; failures are loud, never silent."""
    if not profile.proxy_url_encrypted:
        return None
    try:
        value = decrypt_secret(profile.proxy_url_encrypted, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise ProviderConfigurationError(
            "SYNCHRO_SECRETS_KEY is not configured; cannot decrypt the provider proxy"
        ) from exc
    except SecretDecryptionError as exc:
        raise ProviderConfigurationError(
            "stored provider proxy cannot be decrypted; check SYNCHRO_SECRETS_KEY"
        ) from exc
    return value.strip() or None


def provider_config_from_profile(settings: Settings, profile: ProviderProfile) -> ProviderConfig:
    return ProviderConfig(
        kind=profile.kind,
        base_url=profile.base_url,
        api_key=_decrypted_api_key(settings, profile),
        proxy_url=_decrypted_proxy(settings, profile),
        models=list(profile.models),
        default_model=profile.default_model,
        prices=dict(profile.prices or {}),
    )


def resolve_profile_provider(settings: Settings, profile: ProviderProfile) -> ResolvedProvider:
    config = provider_config_from_profile(settings, profile)
    return ResolvedProvider(
        provider=create_provider(settings, config),
        config=config,
        profile=profile,
    )


async def resolve_project_profile(
    session: AsyncSession, user: User, project: Project
) -> ProviderProfile | None:
    """Return the project's enabled, owned profile, or None for the global fallback."""
    return await find_profile(
        session,
        user.id,
        project.provider_profile_id,
        enabled_only=True,
    )


async def resolve_conversation_profile(
    session: AsyncSession, conversation: Conversation
) -> ProviderProfile | None:
    """Conversation snapshot first, then project, then the user's default.

    Disabled or foreign profiles skip at every level. An explicit conversation
    profile (and a project profile) wins over the user default; the global
    environment is the final fallback when nothing else resolves.
    """
    profile = await find_profile(
        session,
        conversation.user_id,
        conversation.provider_profile_id,
        enabled_only=True,
    )
    if profile is not None:
        return profile

    if conversation.project_id is not None:
        project = await session.get(Project, conversation.project_id)
        if project is not None and project.user_id == conversation.user_id:
            project_profile = await find_profile(
                session,
                conversation.user_id,
                project.provider_profile_id,
                enabled_only=True,
            )
            if project_profile is not None:
                return project_profile

    owner = await session.get(User, conversation.user_id)
    if owner is not None and owner.default_provider_profile_id is not None:
        return await find_profile(
            session,
            owner.id,
            owner.default_provider_profile_id,
            enabled_only=True,
        )
    return None


async def resolve_user_provider(
    session: AsyncSession,
    settings: Settings,
    user_id,
    default_provider: ChatProvider | None = None,
) -> ResolvedProvider | None:
    """Best provider for background work (e.g. file summaries) of one user.

    Prefers the user's default provider profile, then their assigned enabled
    platform provider, and finally the global `.env` provider — but only for the
    platform owner. A non-owner with neither an own profile nor a platform
    provider returns ``None`` (skipped) instead of silently using the global
    provider. Returns ``None`` when nothing usable is configured, so callers can
    skip instead of storing mock output.
    """
    from app.models.user import User

    owner = await session.get(User, user_id)
    if owner is not None and owner.default_provider_profile_id is not None:
        profile = await find_profile(
            session, owner.id, owner.default_provider_profile_id, enabled_only=True
        )
        if profile is not None:
            return resolve_profile_provider(settings, profile)
    platform_provider = await _platform_provider_for_user(session, owner)
    if platform_provider is not None:
        return await _platform_resolved_provider(settings, platform_provider)
    # The global `.env` provider is reserved for the owner; a non-owner with no
    # own profile and no platform provider gets nothing so the caller skips.
    if owner is not None and not owner.is_owner:
        return None
    # `mock` is an internal test-only provider (never a product default). Skip
    # background work under it instead of storing mock-generated output (e.g.
    # fake file summaries) — the old `!= "mock"` guard had the same effect.
    if settings.ai_provider == "mock":
        return None
    provider = default_provider if default_provider is not None else create_provider(settings)
    return ResolvedProvider(provider=provider, config=None, profile=None)


async def resolve_conversation_provider(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    default_provider: ChatProvider | None = None,
) -> ResolvedProvider:
    """Resolve the provider for one chat request.

    Order: conversation snapshot -> project profile -> user default profile
    -> assigned platform provider (managed/trial) -> global environment.
    The global `.env` provider applies only to the platform owner; a non-owner
    with no own profile and no platform provider raises so they are told to add
    their own key instead of being silently served by the shared global provider.
    A configured profile that cannot be decrypted raises instead of falling back,
    because silently using another provider would hide a broken master key. A
    disabled platform provider is skipped and falls back to the global provider.
    """
    profile = await resolve_conversation_profile(session, conversation)
    if profile is not None:
        return resolve_profile_provider(settings, profile)

    owner = await session.get(User, conversation.user_id)
    platform_provider = await _platform_provider_for_user(session, owner)
    if platform_provider is not None:
        return await _platform_resolved_provider(settings, platform_provider)

    # The global `.env` provider is reserved for the owner. A non-owner with no
    # own profile and no platform provider can only work with their own keys, so
    # surface a clear error instead of silently using the shared global provider.
    if owner is not None and not owner.is_owner:
        raise ProviderConfigurationError(NO_PROVIDER_CONFIGURED_MESSAGE)

    provider = default_provider if default_provider is not None else create_provider(settings)
    return ResolvedProvider(provider=provider, config=None, profile=None)


async def _platform_provider_for_user(session: AsyncSession, owner: User | None):
    """Resolve the owner's assigned enabled platform provider (managed/trial)."""
    if owner is None:
        return None
    from app.services.platform_providers import resolve_platform_provider_for_user

    return await resolve_platform_provider_for_user(session, owner)


def _catalog_money(entry: object, key: str) -> float | None:
    """Best-effort RUB price from a raw AITunnel catalog entry field."""
    if not isinstance(entry, dict):
        return None
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number >= 0 else None


async def _platform_chat_prices(settings: Settings, platform_provider) -> dict[str, list[float]]:
    """Prices table (RUB per 1M tokens) for platform-key chat usage.

    Charges the provider's ACTUAL price x ``settings.price_markup`` so platform
    usage never goes below the provider's real cost. Per model the base price
    comes from the AITunnel public catalog actual ``prompt_cost``/``completion``
    cost when available, else the platform provider's stored ``prices``, else
    ``settings.ai_prices``; every value is then multiplied by ``price_markup``.
    """
    markup = settings.price_markup
    raw: dict[str, tuple[float, float]] = {}

    stored = dict(platform_provider.prices or {})
    models = list(platform_provider.models or [])
    # Seed with stored/settings prices for the provider's own models (fallback).
    for model in models or list(dict({**stored, **settings.ai_prices})):
        pair = stored.get(model)
        if pair is None:
            pair = settings.ai_prices.get(model)
        if pair and len(pair) >= 2:
            try:
                raw[model] = (float(pair[0]), float(pair[1]))
            except (TypeError, ValueError):
                continue

    # Overlay catalog ACTUAL prices for every chat model (authoritative).
    base_url = (platform_provider.base_url or "").strip() or settings.resolved_ai_base_url
    if _is_aitunnel(base_url):
        index = await fetch_aitunnel_catalog_index()
        for model, entry in (index.get("chat", {}) or {}).items():
            prompt = _catalog_money(entry, "prompt_cost")
            completion = _catalog_money(entry, "completion_cost")
            if prompt is not None and completion is not None:
                raw[model] = (prompt, completion)

    return {model: [round(p * markup, 6), round(c * markup, 6)] for model, (p, c) in raw.items()}


async def _platform_resolved_provider(settings: Settings, platform_provider) -> ResolvedProvider:
    """Build a resolved provider that runs on the platform key (no user profile).

    Prices for platform-key chat usage are built from the AITunnel catalog actuals
    x markup (see :func:`_platform_chat_prices`).
    """
    from app.services.platform_providers import (
        _apply_prices,
        provider_config_from_platform,
    )

    config = provider_config_from_platform(settings, platform_provider)
    prices = await _platform_chat_prices(settings, platform_provider)
    # Charge the platform key at provider cost x markup even when the exact
    # per-request cost overrides the token price (BUG-025).
    config = _apply_prices(config, prices, charge_markup=settings.price_markup)
    return ResolvedProvider(
        provider=create_provider(settings, config),
        config=config,
        profile=None,
    )
