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
from app.services.provider_profiles import find_profile


class ProviderConfigurationError(ProviderError, ServiceError):
    """A selected profile cannot be used, so silently falling back is unsafe."""

    status_code = 422
    code = "provider_configuration_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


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


def provider_config_from_profile(settings: Settings, profile: ProviderProfile) -> ProviderConfig:
    return ProviderConfig(
        kind=profile.kind,
        base_url=profile.base_url,
        # A mock profile works without the master key even if a demo key was
        # saved earlier; decryption is only needed for real providers.
        api_key="" if profile.kind == "mock" else _decrypted_api_key(settings, profile),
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

    Prefers the user's default provider profile; otherwise the global provider
    when it is a real (non-mock) one. Returns ``None`` when nothing usable is
    configured, so callers can skip instead of storing mock output.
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
        return _platform_resolved_provider(settings, platform_provider)
    if settings.ai_provider != "mock":
        provider = default_provider if default_provider is not None else create_provider(settings)
        return ResolvedProvider(provider=provider, config=None, profile=None)
    return None


async def resolve_conversation_provider(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    default_provider: ChatProvider | None = None,
) -> ResolvedProvider:
    """Resolve the provider for one chat request.

    Order: conversation snapshot -> project profile -> user default profile
    -> assigned platform provider (managed/trial) -> global environment.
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
        return _platform_resolved_provider(settings, platform_provider)

    provider = default_provider if default_provider is not None else create_provider(settings)
    return ResolvedProvider(provider=provider, config=None, profile=None)


async def _platform_provider_for_user(session: AsyncSession, owner: User | None):
    """Resolve the owner's assigned enabled platform provider (managed/trial)."""
    if owner is None:
        return None
    from app.services.platform_providers import resolve_platform_provider_for_user

    return await resolve_platform_provider_for_user(session, owner)


def _platform_resolved_provider(settings: Settings, platform_provider) -> ResolvedProvider:
    """Build a resolved provider that runs on the platform key (no user profile)."""
    from app.services.platform_providers import provider_config_from_platform

    config = provider_config_from_platform(settings, platform_provider)
    return ResolvedProvider(
        provider=create_provider(settings, config),
        config=config,
        profile=None,
    )
