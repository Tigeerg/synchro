from __future__ import annotations

import uuid
from datetime import UTC, datetime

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
from app.schemas.audit import AuditEntryRead, AuditList
from app.schemas.auth import AdminPasswordResetRequest, AdminPasswordResetResponse
from app.schemas.diagnostics import (
    DiagnosticsHistory,
    DiagnosticsLogs,
    DiagnosticsSnapshot,
    DiagnosticsWorkers,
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
    BillingReconciliation,
    ProviderBillingList,
    ProviderBillingRefreshRequest,
    ProviderBillingSnapshotRead,
)
from app.schemas.provider_profiles import (
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
)
from app.schemas.quota import QuotaList, QuotaRead, QuotaUpdate
from app.schemas.server_settings import (
    ServerSettingsEditable,
    ServerSettingsPatch,
    ServerSettingsRead,
)
from app.services.admin_users import list_admin_users, update_admin_user_access
from app.services.analytics import get_analytics
from app.services.audit import list_entries, record
from app.services.auth import reset_user_password
from app.services.billing_reconcile import reconcile_billing
from app.services.diagnostics import (
    build_bundle,
    build_history,
    build_snapshot,
    build_worker_warning,
    load_service_log,
)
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
    effective_platform_provider,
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
from app.services.server_settings import (
    get_settings as get_server_settings,
)
from app.services.server_settings import (
    update_settings as update_server_settings,
)
from app.services.skill_curation import check_catalog_integrity, skill_failure_rates
from app.services.user_preset_access import list_preset_access, replace_preset_access
from app.services.worker_limits import get_worker_stats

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
    await record(session, user.id, "invite.create", target_type="invite", target_id=str(invite.id))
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
    await record(session, user.id, "invite.update", target_type="invite", target_id=str(invite_id))
    return _invite_to_read(invite, settings)


@router.post("/invites/{invite_id}/revoke", response_model=InviteRead)
async def post_admin_invites_revoke(
    invite_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> InviteRead:
    invite = await revoke_invite(session, invite_id)
    await record(session, user.id, "invite.revoke", target_type="invite", target_id=str(invite_id))
    return _invite_to_read(invite, settings)


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_invite(
    invite_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_invite(session, invite_id)
    await record(session, user.id, "invite.delete", target_type="invite", target_id=str(invite_id))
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
    await record(
        session, user.id, "user.password_reset", target_type="user", target_id=str(user_id)
    )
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
    result = await update_admin_user_access(session, user_id, payload)
    await record(session, user.id, "user.access", target_type="user", target_id=str(user_id))
    return result


@router.patch("/users/{user_id}/quotas", response_model=QuotaRead)
async def patch_user_quotas(
    user_id: uuid.UUID,
    payload: QuotaUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> QuotaRead:
    result = await update_quota(session, user_id, payload)
    await record(session, user.id, "user.quota", target_type="user", target_id=str(user_id))
    return result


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
    await record(session, user.id, "user.preset_access", target_type="user", target_id=str(user_id))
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


@router.get("/provider-billing/reconcile", response_model=BillingReconciliation)
async def get_admin_provider_billing_reconcile(
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> BillingReconciliation:
    """Our estimated spend vs the latest AITunnel snapshot, per model + diff."""
    return await reconcile_billing(session, user)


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


@router.get("/diagnostics/workers", response_model=DiagnosticsWorkers)
async def get_admin_diagnostics_workers(
    user: User = Depends(get_owner_user),
    settings: Settings = Depends(get_app_settings),
) -> DiagnosticsWorkers:
    stats = get_worker_stats(settings)
    return DiagnosticsWorkers(
        at=datetime.now(UTC).isoformat(),
        warning=build_worker_warning(stats),
        **stats,
    )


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
    result = await create_platform_provider(session, settings, payload)
    await record(
        session,
        user.id,
        "platform_provider.create",
        target_type="platform_provider",
        target_id=str(result.id),
    )
    return result


@router.patch("/platform-providers/{provider_id}", response_model=PlatformProviderRead)
async def patch_admin_platform_provider(
    provider_id: uuid.UUID,
    payload: PlatformProviderUpdate,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> PlatformProviderRead:
    result = await update_platform_provider(session, settings, provider_id, payload)
    await record(
        session,
        user.id,
        "platform_provider.update",
        target_type="platform_provider",
        target_id=str(provider_id),
    )
    return result


@router.delete("/platform-providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_platform_provider(
    provider_id: uuid.UUID,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_platform_provider(session, provider_id)
    await record(
        session,
        user.id,
        "platform_provider.delete",
        target_type="platform_provider",
        target_id=str(provider_id),
    )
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
    key, and returns the usual model catalog. A provider without a stored key
    has no usable key and is rejected with 422 by the discovery service if
    models are requested anyway.
    """
    provider = await get_platform_provider(session, provider_id)
    base_url = (provider.base_url or "").strip()
    if not base_url:
        raise ValidationError("platform provider has no base URL; cannot discover models")

    api_key: str | None = None
    if provider.api_key_encrypted:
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


# --- server settings (Step A5.3) -------------------------------------------


async def _read_only_server_settings(
    session: AsyncSession, settings: Settings
) -> dict[str, object]:
    """Non-secret, env-driven values the owner needs but cannot edit from the DB.

    ``default_provider``/``default_model`` report the EFFECTIVE provider: the
    kind and default model of the first ENABLED platform provider when one
    exists, otherwise the environment fallback. ``default_provider_source`` says
    where that value came from (``"platform"`` vs ``"env"``) and
    ``default_provider_name`` carries the platform provider's display name so the
    admin can see which key is active. As before, credentials/keys are excluded
    so the panel never exposes a secret over the wire.
    """
    provider = await effective_platform_provider(session)
    if provider is not None:
        default_provider = provider.kind
        default_model = provider.default_model or settings.default_model
        provider_source = "platform"
        provider_name = provider.name
    else:
        default_provider = settings.ai_provider
        default_model = settings.default_model
        provider_source = "env"
        provider_name = None
    return {
        "edition": settings.edition,
        "default_provider": default_provider,
        "default_model": default_model,
        "default_provider_source": provider_source,
        "default_provider_name": provider_name,
        "allow_registration": settings.allow_registration,
        "web_search_provider": settings.web_search_provider,
        "public_base_url": settings.public_base_url,
    }


async def _settings_response(session: AsyncSession, settings: Settings) -> ServerSettingsRead:
    editable = await get_server_settings(session)
    return ServerSettingsRead(
        editable=ServerSettingsEditable(**editable),
        read_only=await _read_only_server_settings(session, settings),
    )


@router.get("/settings", response_model=ServerSettingsRead)
async def get_admin_settings(
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ServerSettingsRead:
    return await _settings_response(session, settings)


@router.patch("/settings", response_model=ServerSettingsRead)
async def patch_admin_settings(
    payload: ServerSettingsPatch,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ServerSettingsRead:
    patch = payload.model_dump(exclude_unset=True)
    if patch:
        await update_server_settings(session, patch, user.id)
    return await _settings_response(session, settings)


# --- audit log (Step A5.3) --------------------------------------------------


@router.get("/audit", response_model=AuditList)
async def get_admin_audit(
    action: str | None = None,
    actor_id: uuid.UUID | None = None,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AuditList:
    entries, emails, total = await list_entries(
        session,
        action=action,
        actor_id=actor_id,
        dt_from=from_,
        dt_to=to,
        limit=limit,
        offset=offset,
    )
    items = [
        AuditEntryRead(
            id=entry.id,
            created_at=entry.created_at,
            actor_id=entry.actor_id,
            actor_email=emails.get(entry.actor_id) if entry.actor_id is not None else None,
            action=entry.action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            details=entry.details,
        )
        for entry in entries
    ]
    return AuditList(items=items, total=total)


@router.get("/skills/integrity")
async def get_admin_skills_integrity(
    _: User = Depends(get_owner_user),
) -> dict:
    """Owner-only: catalog ↔ handler integrity problems (S5 curation)."""
    problems = await check_catalog_integrity()
    return {"problems": problems, "ok": not problems}


@router.get("/skills/coverage")
async def get_admin_skills_coverage(
    since: datetime | None = None,
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Owner-only: production failure rates per skill_key from the tool_runs
    journal, ordered by failure rate descending (S5 curation signal)."""
    items = await skill_failure_rates(session, since=since, owner_user_id=user.id)
    return {"generated_at": datetime.now(UTC).isoformat(), "items": items}
