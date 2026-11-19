from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.schemas.chat import ModelList, ModelRead
from app.services.provider_profiles import find_profile, get_owned_profile

router = APIRouter(prefix="/models", tags=["models"])

_DISPLAY_NAMES = {
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.1-pro-preview": "Gemini 3.1 Pro",
    "gemini-2.5-flash": "Gemini 2.5 Flash",
    "gemini-2.5-pro": "Gemini 2.5 Pro",
    "deepseek-v4-pro": "DeepSeek V4 Pro",
    "deepseek-v4-flash": "DeepSeek V4 Flash",
    "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "deepseek-chat": "DeepSeek Chat",
}


def _display_name(model: str) -> str:
    return _DISPLAY_NAMES.get(model, model.replace("-", " ").title())


def _model_list(
    *,
    provider: str,
    default_model: str,
    models: list[str],
) -> ModelList:
    return ModelList(
        default_model=default_model,
        provider=provider,
        models=[
            ModelRead(id=model, name=_display_name(model), provider=provider) for model in models
        ],
    )


@router.get("", response_model=ModelList)
async def list_models(
    provider_profile_id: uuid.UUID | None = Query(default=None),
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ModelList:
    if provider_profile_id is not None:
        profile: ProviderProfile = await get_owned_profile(session, user, provider_profile_id)
        return _model_list(
            provider=profile.kind,
            default_model=profile.default_model,
            models=list(profile.models),
        )

    # A user-chosen default provider feeds the client's default model when there
    # is no explicit profile; otherwise fall back to the global environment.
    if user.default_provider_profile_id is not None:
        default_profile = await find_profile(
            session, user.id, user.default_provider_profile_id, enabled_only=True
        )
        if default_profile is not None:
            return _model_list(
                provider=default_profile.kind,
                default_model=default_profile.default_model,
                models=list(default_profile.models),
            )

    # The account's subscription (platform provider) defines which models the
    # user may use. Prefer it over the global env so managed/trial users never
    # see the test "mock" provider or stale env model lists.
    from app.services.platform_providers import resolve_platform_provider_for_user

    platform_provider = await resolve_platform_provider_for_user(session, user)
    if platform_provider is not None and platform_provider.models:
        return _model_list(
            provider=platform_provider.kind,
            default_model=platform_provider.default_model,
            models=list(platform_provider.models),
        )

    return _model_list(
        provider=settings.ai_provider,
        default_model=settings.default_model,
        models=settings.model_list,
    )
