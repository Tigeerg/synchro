from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_app_settings,
    get_current_user,
    get_optional_current_user,
    get_session,
)
from app.core.config import Settings
from app.models.user import User
from app.schemas.oauth import (
    OAuthLink,
    OAuthLinksRead,
    OAuthProvidersRead,
    OAuthProviderStatus,
    OAuthStartRead,
)
from app.services.errors import AuthenticationError
from app.services.oauth import (
    OAuthFlowError,
    handle_oauth_callback,
    list_links,
    providers_status,
    start_oauth_url,
    unlink_provider,
)

router = APIRouter(prefix="/auth/oauth", tags=["auth"])


def _frontend_origin(settings: Settings) -> str:
    return (settings.frontend_base_url or settings.public_base_url).strip().rstrip("/")


@router.get("/providers", response_model=OAuthProvidersRead)
async def providers(settings: Settings = Depends(get_app_settings)) -> OAuthProvidersRead:
    items = [OAuthProviderStatus(**row) for row in providers_status(settings)]
    return OAuthProvidersRead(items=items)


@router.get("/links", response_model=OAuthLinksRead)
async def links(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OAuthLinksRead:
    accounts = await list_links(session, user.id)
    return OAuthLinksRead(items=[OAuthLink.model_validate(a) for a in accounts])


@router.get("/{provider}/start", response_model=OAuthStartRead)
async def start(
    provider: str,
    mode: str = Query(default="login", pattern="^(login|link)$"),
    current_user: User | None = Depends(get_optional_current_user),
    settings: Settings = Depends(get_app_settings),
) -> OAuthStartRead:
    if mode == "link" and current_user is None:
        raise AuthenticationError("authentication required")
    url = start_oauth_url(
        settings, provider, mode, user_id=current_user.id if mode == "link" else None
    )
    return OAuthStartRead(url=url)


@router.get("/{provider}/callback")
async def callback(
    request: Request,
    provider: str,
    code: str = Query(),
    state: str = Query(),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RedirectResponse:
    transport = getattr(request.app.state, "oauth_transport", None)  # injectable in tests
    try:
        target = await handle_oauth_callback(
            session,
            settings,
            provider=provider,
            code=code,
            state_token=state,
            transport=transport,
        )
        return RedirectResponse(target, status_code=302)
    except OAuthFlowError as exc:
        path = "/settings" if exc.route == "settings" else "/login"
        redirect_url = f"{_frontend_origin(settings)}{path}#oauth=error&reason={exc.reason}"
        return RedirectResponse(redirect_url, status_code=302)


@router.delete("/{provider}", status_code=204)
async def unlink(
    provider: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await unlink_provider(session, user.id, provider)
