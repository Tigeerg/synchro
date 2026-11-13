from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_owner_user, get_session
from app.core.config import Settings
from app.core.secrets import (
    SecretDecryptionError,
    SecretsNotConfigured,
    decrypt_secret,
)
from app.models.user import User
from app.schemas.admin_users import AdminUserAccessUpdate, AdminUserList, AdminUserRead
from app.schemas.analytics import AnalyticsResponse
from app.schemas.auth import AdminPasswordResetRequest, AdminPasswordResetResponse
from app.schemas.diagnostics import (
    DiagnosticsHistory,
    DiagnosticsLogs,
    DiagnosticsSnapshot,
)
from app.schemas.invite import InviteCreate, InviteList, InviteRead, InviteUpdate
from app.schemas.platform_providers import (
    PlatformProviderCreate,
    PlatformProviderList,
    PlatformProviderRead,
    PlatformProviderUpdate,
)
from app.schemas.preset_access import PresetAccessRead, PresetAccessUpdate
from app.schemas.provider_billing import (
    ProviderBillingList,
    ProviderBillingRefreshRequest,
    ProviderBillingSnapshotRead,
)
from app.schemas.provider_profiles import (
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
)
from app.schemas.quota import QuotaList, QuotaRead, QuotaUpdate
from app.services.admin_users import list_admin_users, update_admin_user_access
from app.services.analytics import get_analytics
from app.services.auth import reset_user_password
from app.services.diagnostics import build_bundle, build_history, build_snapshot, load_service_log
from app.services.errors import NotFoundError, SecretsUnavailableError, ValidationError
from app.services.invites import (
    create_invite,
    decrypt_invite_code,
    delete_invite,
    invite_status,
    list_invites,
    revoke_invite,
    update_invite,
)
from app.services.platform_providers import (
    create_platform_provider,
    delete_platform_provider,
    get_platform_provider,
    list_platform_providers,
    update_platform_provider,
)
from app.services.provider_billing import (
    list_billing_snapshots,
    refresh_billing_snapshot,
)
from app.services.provider_models import discover_models
from app.services.quotas import list_quotas, update_quota
from app.services.user_preset_access import list_preset_access, replace_preset_access

router = APIRouter(prefix="/admin", tags=["admin"])


def _invite_to_read(invite, settings: Settings) -> InviteRead:
    """Serialize an invite row with its status and (owner-only) recoverable code.

    ``code``/``link`` are filled from the Fernet-encrypted copy when available,
    else ``None``. All invite routes sit behind ``get_owner_user``, so exposing
    the plaintext here is safe. ``link`` is absolute when ``public_base_url`` is
    configured (so the owner can copy a ready-to-use URL), otherwise a relative
    path the browser resolves against its own origin.
    """
    code = decrypt_invite_code(invite, settings)
    link: str | None = None
    if code:
        path = f"/register?invite={code}"
        base = (settings.public_base_url or "").rstrip("/")
        link = f"{base}{path}" if base else path
    return InviteRead.model_validate(
        {
            **invite.__dict__,
            "status": invite_status(invite),
            "code": code,
            "link": link,
        }
    )


@router.get("/invites", response_model=InviteList)
async def get_admin_invites(
    _: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> InviteList:
    invites = await list_invites(session)
    return InviteList(items=[_invite_to_read(i, settings) for i in invites])


@router.post("/invites", response_model=InviteRead, status_code=201)
async def post_admin_invites(
    payload: InviteCreate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> InviteRead:
    invite, _ = await create_invite(session, user, payload, settings)
    return _invite_to_read(invite, settings)


@router.patch("/invites/{invite_id}", response_model=InviteRead)
async def patch_admin_invite(
    invite_id: uuid.UUID,
    payload: InviteUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> InviteRead:
    invite = await update_invite(
        session,
        invite_id,
        fields=payload.model_fields_set,
        max_uses=payload.max_uses,
        expires_at=payload.expires_at,
        note=payload.note,
    )
    return _invite_to_read(invite, settings)


@router.post("/invites/{invite_id}/revoke", response_model=InviteRead)
async def post_admin_invites_revoke(
    invite_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> InviteRead:
    invite = await revoke_invite(session, invite_id)
    return _invite_to_read(invite, settings)


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_invite(
    invite_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_invite(session, invite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/quotas", response_model=QuotaList)
async def get_admin_quotas(
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> QuotaList:
    return await list_quotas(session, settings)


@router.post("/users/{user_id}/password", response_model=AdminPasswordResetResponse)
async def post_user_password_reset(
    user_id: uuid.UUID,
    payload: AdminPasswordResetRequest,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AdminPasswordResetResponse:
    target = await session.get(User, user_id)
    if target is None:
        raise NotFoundError("user not found")
    email, password = await reset_user_password(session, target, payload.new_password)
    return AdminPasswordResetResponse(email=email, password=password)


@router.get("/users", response_model=AdminUserList)
async def get_admin_users(
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AdminUserList:
    return AdminUserList(items=await list_admin_users(session))


@router.patch("/users/{user_id}/access", response_model=AdminUserRead)
async def patch_admin_user_access(
    user_id: uuid.UUID,
    payload: AdminUserAccessUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AdminUserRead:
    return await update_admin_user_access(session, user_id, payload)


@router.patch("/users/{user_id}/quotas", response_model=QuotaRead)
async def patch_user_quotas(
    user_id: uuid.UUID,
    payload: QuotaUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> QuotaRead:
    return await update_quota(session, user_id, payload)


@router.get("/users/{user_id}/preset-access", response_model=PresetAccessRead)
async def get_admin_user_preset_access(
    user_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> PresetAccessRead:
    target = await session.get(User, user_id)
    if target is None:
        raise NotFoundError("user not found")
    keys = await list_preset_access(session, user_id)
    return PresetAccessRead(user_id=user_id, preset_keys=keys)


@router.put("/users/{user_id}/preset-access", response_model=PresetAccessRead)
async def put_admin_user_preset_access(
    user_id: uuid.UUID,
    payload: PresetAccessUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> PresetAccessRead:
    keys = await replace_preset_access(session, user_id, payload.preset_keys, user.id)
    return PresetAccessRead(user_id=user_id, preset_keys=keys)


@router.get("/analytics", response_model=AnalyticsResponse)
async def get_admin_analytics(
    days: int = Query(30, ge=0, le=365),
    hours: int | None = Query(default=None, ge=1, le=168),
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AnalyticsResponse:
    return await get_analytics(session, days, hours)


@router.get("/provider-billing", response_model=ProviderBillingList)
async def get_admin_provider_billing(
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> ProviderBillingList:
    rows = await list_billing_snapshots(session, user.id, limit=limit)
    return ProviderBillingList(items=[ProviderBillingSnapshotRead.model_validate(r) for r in rows])


@router.post(
    "/provider-billing/refresh",
    response_model=ProviderBillingSnapshotRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_admin_provider_billing_refresh(
    payload: ProviderBillingRefreshRequest,
    request: Request,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ProviderBillingSnapshotRead:
    transport = getattr(request.app.state, "provider_billing_transport", None)
    snapshot = await refresh_billing_snapshot(session, settings, user, payload, transport=transport)
    return ProviderBillingSnapshotRead.model_validate(snapshot)


@router.get("/diagnostics", response_model=DiagnosticsSnapshot)
async def get_admin_diagnostics(
    user: User = Depends(get_owner_user),
    settings: Settings = Depends(get_app_settings),
) -> DiagnosticsSnapshot:
    return build_snapshot(settings.diagnostics_dir, settings.diagnostics_stale_seconds)


@router.get("/diagnostics/history", response_model=DiagnosticsHistory)
async def get_admin_diagnostics_history(
    hours: int = Query(24, ge=1, le=168),
    points: int = Query(240, ge=10, le=1000),
    user: User = Depends(get_owner_user),
    settings: Settings = Depends(get_app_settings),
) -> DiagnosticsHistory:
    return build_history(settings.diagnostics_dir, hours, points)


@router.get("/diagnostics/logs/{service}", response_model=DiagnosticsLogs)
async def get_admin_diagnostics_logs(
    service: str,
    lines: int = Query(200, ge=10, le=1000),
    user: User = Depends(get_owner_user),
    settings: Settings = Depends(get_app_settings),
) -> DiagnosticsLogs:
    resolved, text = load_service_log(settings.diagnostics_dir, service, lines)
    return DiagnosticsLogs(service=resolved, text=text)


@router.get("/diagnostics/bundle")
async def get_admin_diagnostics_bundle(
    user: User = Depends(get_owner_user),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    data, filename = build_bundle(settings.diagnostics_dir, settings.diagnostics_stale_seconds)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/platform-providers", response_model=PlatformProviderList)
async def get_admin_platform_providers(
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> PlatformProviderList:
    return PlatformProviderList(items=await list_platform_providers(session))


@router.post(
    "/platform-providers",
    response_model=PlatformProviderRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_admin_platform_provider(
    payload: PlatformProviderCreate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> PlatformProviderRead:
    return await create_platform_provider(session, settings, payload)


@router.patch("/platform-providers/{provider_id}", response_model=PlatformProviderRead)
async def patch_admin_platform_provider(
    provider_id: uuid.UUID,
    payload: PlatformProviderUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> PlatformProviderRead:
    return await update_platform_provider(session, settings, provider_id, payload)


@router.delete("/platform-providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_platform_provider(
    provider_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_platform_provider(session, provider_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/platform-providers/{provider_id}/discover-models",
    response_model=ModelDiscoveryResult,
)
async def post_admin_platform_provider_discover_models(
    provider_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ModelDiscoveryResult:
    """Discover the platform provider's model catalog using its STORED key.

    The admin "Ключ платформы" editor edits a ``PlatformProvider``, whose key is
    encrypted and is not a ``ProviderProfile``, so the generic discovery endpoint
    cannot decrypt it. This route decrypts the stored key (never logging or
    returning it), builds a discovery request from the provider's base URL and
    key, and returns the usual model catalog. A ``mock`` provider or a provider
    without a stored key has no usable key and is rejected with 422 by the
    discovery service if models are requested anyway.
    """
    provider = await get_platform_provider(session, provider_id)
    base_url = (provider.base_url or "").strip()
    if not base_url:
        raise ValidationError("platform provider has no base URL; cannot discover models")

    api_key: str | None = None
    if provider.kind != "mock" and provider.api_key_encrypted:
        try:
            api_key = decrypt_secret(provider.api_key_encrypted, settings.secrets_key) or None
        except SecretsNotConfigured as exc:
            raise SecretsUnavailableError(str(exc)) from exc
        except SecretDecryptionError as exc:
            raise SecretsUnavailableError(
                "stored platform provider API key cannot be decrypted"
            ) from exc

    payload = ModelDiscoveryRequest(base_url=base_url, api_key=api_key)
    transport = getattr(request.app.state, "provider_models_transport", None)
    return await discover_models(session, settings, user, payload, transport=transport)
