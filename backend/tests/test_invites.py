from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import SecretStr
from sqlalchemy import select, text

from app.core.config import Settings
from app.core.secrets import decrypt_secret
from app.main import create_app
from app.models.invite import Invite
from app.models.user import User
from app.services.invites import (
    code_hint,
    generate_code,
    hash_code,
    invite_status,
    validate_and_consume,
)
from tests.conftest import PASSWORD, TEST_SECRET


def _app(
    tmp_path,
    *,
    invite_only: bool = True,
    allow_registration: bool = True,
    **extra,
) -> object:
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'invites.db'}",
        jwt_secret=TEST_SECRET,
        secrets_key=SecretStr(TEST_SECRET),
        allow_registration=allow_registration,
        invite_only=invite_only,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
        **extra,
    )
    application = create_app(settings)
    return application


async def _seed_invite(app, *, code: str = "seed-invite-code", **overrides) -> Invite:
    """Insert an invite row directly so a code can bootstrap invite-only mode."""
    row = {
        "code_hash": hash_code(code),
        "code_hint": code_hint(code),
        "created_by": uuid.UUID("00000000-0000-0000-0000-000000000000"),
        "tier": "byok",
        "max_uses": 100,
        "used_count": 0,
        "revoked": False,
    }
    row.update(overrides)
    async with app.state.db.session_factory() as session:
        # Bootstrap: the first registrant needs an invite, but no owner exists
        # yet to own it. Relax FK enforcement for the seed row only.
        await session.execute(text("PRAGMA foreign_keys=OFF"))
        invite = Invite(**row)
        session.add(invite)
        await session.commit()
        await session.refresh(invite)
        return invite


async def _register(client: httpx.AsyncClient, email: str, code: str | None) -> httpx.Response:
    payload = {"email": email, "password": PASSWORD}
    if code is not None:
        payload["invite_code"] = code
    return await client.post("/api/v1/auth/register", json=payload)


async def _create_invite(client: httpx.AsyncClient, headers: dict, **payload) -> httpx.Response:
    return await client.post("/api/v1/admin/invites", headers=headers, json=payload)


# --- config / code helpers -------------------------------------------------


def test_invite_only_defaults_to_false() -> None:
    assert Settings().invite_only is False


def test_code_helpers() -> None:
    code = generate_code()
    assert len(code) >= 8
    # Unambiguous alphabet: no I, O, 0, 1.
    assert all(char in "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" for char in code)
    assert hash_code(" abc ") == hashlib.sha256(b"abc").hexdigest()
    assert code_hint("some-code-1234") == "1234"


def test_invite_status_helpers() -> None:
    now = datetime.now(UTC)
    active = Invite(revoked=False, expires_at=None, max_uses=5, used_count=2)
    assert invite_status(active, now) == "active"
    used = Invite(revoked=False, expires_at=None, max_uses=1, used_count=1)
    assert invite_status(used, now) == "used_up"
    expired = Invite(revoked=False, expires_at=now - timedelta(days=1), max_uses=0, used_count=0)
    assert invite_status(expired, now) == "expired"
    revoked = Invite(revoked=True, expires_at=None, max_uses=0, used_count=0)
    assert invite_status(revoked, now) == "revoked"


# --- invite-only registration gate -----------------------------------------


async def test_invite_only_requires_code(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(app, code="seed-invite-code")
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            # No code -> 403, even though registration is otherwise open.
            no_code = await _register(http, "nocode@example.com", None)
            assert no_code.status_code == 403

            # Bad code -> 403.
            bad = await _register(http, "bad@example.com", "definitely-not-a-code")
            assert bad.status_code == 403

            # Valid code -> 201, account becomes owner (first user).
            ok = await _register(http, "invited@example.com", "seed-invite-code")
            assert ok.status_code == 201, ok.text
            assert ok.json()["user"]["is_owner"] is True
    finally:
        await app.state.db.dispose()


async def test_invite_only_valid_code_sets_tier_and_quota_and_consumes(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    invite = await _seed_invite(
        app,
        code="managed-seed-code",
        tier="managed",
        max_uses=10,
        default_token_limit=5000,
        default_cost_limit=12.5,
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await _register(http, "managed@example.com", "managed-seed-code")
            assert response.status_code == 201, response.text
            user = response.json()["user"]
            assert user["is_owner"] is True  # first user bootstraps the instance

        async with app.state.db.session_factory() as session:
            stored = await session.scalar(select(User).where(User.email == "managed@example.com"))
            assert stored is not None
            assert stored.tier == "managed"
            assert stored.invite_id == invite.id
            assert stored.monthly_token_limit == 5000
            assert stored.monthly_cost_limit == 12.5
            # Consumes a second use (max_uses=10); code stays valid. The direct
            # caller is responsible for committing the claim.
            consumed = await validate_and_consume(session, "managed-seed-code")
            assert consumed is not None
            await session.commit()
            refreshed = await session.get(Invite, invite.id)
            assert refreshed.used_count == 2
    finally:
        await app.state.db.dispose()


async def test_valid_invite_allows_registration_when_open_registration_off(tmp_path) -> None:
    # Regression: SYNCHRO_ALLOW_REGISTRATION=false used to reject EVERY
    # registration with 403 before the invite code was even considered.
    app = _app(tmp_path, invite_only=False, allow_registration=False)
    await app.state.db.create_all()
    await _seed_invite(app, code="closed-beta-code")
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            # Bootstrap the first user (always allowed as the instance owner).
            first = await _register(http, "owner@example.com", None)
            assert first.status_code == 201, first.text
            # No invite -> closed now that a user exists.
            denied = await _register(http, "nobody@example.com", None)
            assert denied.status_code == 403
            # Valid invite -> 201 even with open registration disabled.
            ok = await _register(http, "invited@example.com", "closed-beta-code")
            assert ok.status_code == 201, ok.text
    finally:
        await app.state.db.dispose()


async def test_valid_invite_allows_registration_with_invite_only_and_closed_open(
    tmp_path,
) -> None:
    app = _app(tmp_path, invite_only=True, allow_registration=False)
    await app.state.db.create_all()
    await _seed_invite(app, code="closed-beta-code-2")
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            ok = await _register(http, "invited2@example.com", "closed-beta-code-2")
            assert ok.status_code == 201, ok.text
    finally:
        await app.state.db.dispose()


async def test_invite_only_rejects_expired_and_used_up_and_revoked(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(
        app,
        code="expired-code",
        expires_at=datetime.now(UTC) - timedelta(hours=1),
    )
    await _seed_invite(app, code="usedup-code", max_uses=1, used_count=1)
    await _seed_invite(app, code="revoked-code", revoked=True)
    await _seed_invite(app, code="valid-code", max_uses=10)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            assert (await _register(http, "e@example.com", "expired-code")).status_code == 403
            assert (await _register(http, "u@example.com", "usedup-code")).status_code == 403
            assert (await _register(http, "r@example.com", "revoked-code")).status_code == 403
            assert (await _register(http, "v@example.com", "valid-code")).status_code == 201
    finally:
        await app.state.db.dispose()


async def test_invite_off_mode_ignores_code_and_missing(tmp_path) -> None:
    # invite_only default False -> registration works without a code (existing
    # behavior) and an unused invite_code is simply accepted/ignored.
    app = _app(tmp_path, invite_only=False)
    await app.state.db.create_all()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            plain = await _register(http, "plain@example.com", None)
            assert plain.status_code == 201
            with_code = await _register(http, "code@example.com", "some-unused-code")
            assert with_code.status_code == 201

        async with app.state.db.session_factory() as session:
            user = await session.scalar(select(User).where(User.email == "code@example.com"))
            assert user is not None
            assert user.tier == "byok"
            assert user.invite_id is None
    finally:
        await app.state.db.dispose()


# --- admin invite management ------------------------------------------------


async def test_admin_create_is_byok_and_stores_encrypted_code(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    response = await _create_invite(
        client,
        owner["headers"],
        max_uses=3,
        note="beta tester",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert "code" in body
    code = body["code"]
    # No tier chosen at creation anymore: every invite is byok.
    assert body["tier"] == "byok"
    assert body["max_uses"] == 3
    assert body["used_count"] == 0
    assert body["status"] == "active"
    assert body["note"] == "beta tester"
    assert body["link"] == f"/register?invite={code}"
    assert code[-4:] == body["code_hint"]

    async with app.state.db.session_factory() as session:
        invite = await session.get(Invite, uuid.UUID(body["id"]))
        assert invite is not None
        # The hash is still what matches at redemption...
        assert invite.code_hash == hash_code(code)
        # ...and the plaintext is recoverable from the encrypted copy.
        assert invite.code_encrypted is not None
        assert decrypt_secret(invite.code_encrypted, TEST_SECRET) == code
        assert invite.tier == "byok"
        assert invite.default_token_limit is None
        assert invite.default_cost_limit is None
        assert invite.used_count == 0


async def test_admin_list_returns_decrypted_code_and_link(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=2)
    code = created.json()["code"]

    listing = await client.get("/api/v1/admin/invites", headers=owner["headers"])
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert any(item["id"] == created.json()["id"] for item in items)
    match = next(item for item in items if item["id"] == created.json()["id"])
    # The plaintext code is recoverable (owner-only list) for later copying.
    assert match["code"] == code
    assert match["link"] == f"/register?invite={code}"
    assert match["code_hint"] == code[-4:]


async def test_invite_link_uses_public_base_url(tmp_path) -> None:
    """With a public base URL the invite link is absolute (copy-ready)."""
    app = _app(tmp_path, invite_only=False, public_base_url="https://synchroai.ru/")
    await app.state.db.create_all()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            registered = await _register(http, "owner2@example.com", None)
            assert registered.status_code == 201
            token = registered.json()["tokens"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            created = await _create_invite(http, headers, max_uses=1)
            code = created.json()["code"]
            listing = await http.get("/api/v1/admin/invites", headers=headers)
            match = next(
                item for item in listing.json()["items"] if item["id"] == created.json()["id"]
            )
            assert match["link"] == f"https://synchroai.ru/register?invite={code}"
    finally:
        await app.state.db.dispose()


async def test_admin_update_invite(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=2)
    invite_id = created.json()["id"]

    updated = await client.patch(
        f"/api/v1/admin/invites/{invite_id}",
        headers=owner["headers"],
        json={"note": "pilot for Anna", "max_uses": 10, "expires_at": None},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["note"] == "pilot for Anna"
    assert body["max_uses"] == 10
    assert body["expires_at"] is None


async def test_admin_update_invite_clears_note_and_expiry(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=2)
    invite_id = created.json()["id"]
    await client.patch(
        f"/api/v1/admin/invites/{invite_id}",
        headers=owner["headers"],
        json={"note": "temp"},
    )

    cleared = await client.patch(
        f"/api/v1/admin/invites/{invite_id}",
        headers=owner["headers"],
        json={"note": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["note"] is None


async def test_admin_revoke(client: httpx.AsyncClient, owner: dict, app) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=5)
    invite_id = created.json()["id"]
    code = created.json()["code"]

    revoked = await client.post(
        f"/api/v1/admin/invites/{invite_id}/revoke", headers=owner["headers"]
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    # A revoked code can no longer be consumed (even though it was valid before).
    async with app.state.db.session_factory() as session:
        consumed = await validate_and_consume(session, code)
        assert consumed is None
        stored = await session.get(Invite, uuid.UUID(invite_id))
        assert stored is not None
        assert stored.used_count == 0
        assert stored.revoked is True


async def test_admin_revoke_unknown_returns_404(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/admin/invites/00000000-0000-0000-0000-000000000000/revoke",
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_admin_invites_require_owner(client: httpx.AsyncClient, owner: dict) -> None:
    second = await _register(client, "other@example.com", None)
    assert second.status_code == 201
    headers = {"Authorization": f"Bearer {second.json()['tokens']['access_token']}"}

    listing = await client.get("/api/v1/admin/invites", headers=headers)
    assert listing.status_code == 403
    create = await _create_invite(client, headers, max_uses=1)
    assert create.status_code == 403
    revoke = await client.post(
        "/api/v1/admin/invites/00000000-0000-0000-0000-000000000000/revoke",
        headers=headers,
    )
    assert revoke.status_code == 403
    delete = await client.delete(
        "/api/v1/admin/invites/00000000-0000-0000-0000-000000000000",
        headers=headers,
    )
    assert delete.status_code == 403


async def test_admin_delete_removes_invite(client: httpx.AsyncClient, owner: dict, app) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=5)
    invite_id = created.json()["id"]
    code = created.json()["code"]

    deleted = await client.delete(f"/api/v1/admin/invites/{invite_id}", headers=owner["headers"])
    assert deleted.status_code == 204

    # The row is gone and the code can no longer be redeemed.
    async with app.state.db.session_factory() as session:
        assert await session.get(Invite, uuid.UUID(invite_id)) is None
        assert await validate_and_consume(session, code) is None

    # Removing again is a 404.
    again = await client.delete(f"/api/v1/admin/invites/{invite_id}", headers=owner["headers"])
    assert again.status_code == 404


async def test_admin_delete_unknown_returns_404(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.delete(
        "/api/v1/admin/invites/00000000-0000-0000-0000-000000000000",
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_max_uses_zero_is_unlimited(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_invite(client, owner["headers"], max_uses=0)
    code = created.json()["code"]

    for i in range(3):
        response = await _register(client, f"multi{i}@example.com", code)
        assert response.status_code == 201, response.text


async def test_expiry_respected_by_registration(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(app, code="expiring-code", max_uses=100)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            # Valid now -> 201.
            ok = await _register(http, "expiry-ok@example.com", "expiring-code")
            assert ok.status_code == 201

        # Force the stored expiry into the past, then confirm rejection.
        async with app.state.db.session_factory() as session:
            stored_invite = await session.scalar(
                select(Invite).where(Invite.code_hash == hash_code("expiring-code"))
            )
            stored_invite.expires_at = datetime.now(UTC) - timedelta(hours=1)
            await session.commit()

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            later = await _register(http, "expiry-later@example.com", "expiring-code")
            assert later.status_code == 403
    finally:
        await app.state.db.dispose()


# --- atomic consumption ------------------------------------------------


async def test_successful_registration_increments_used_count_once(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(app, code="inc-code", max_uses=10)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await _register(http, "inc@example.com", "inc-code")
            assert response.status_code == 201, response.text

        async with app.state.db.session_factory() as session:
            stored = await session.scalar(
                select(Invite).where(Invite.code_hash == hash_code("inc-code"))
            )
            assert stored is not None
            assert stored.used_count == 1
    finally:
        await app.state.db.dispose()


async def test_failed_registration_does_not_consume_invite(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(app, code="dup-code", max_uses=10)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            # First registration consumes one use.
            first = await _register(http, "dup@example.com", "dup-code")
            assert first.status_code == 201, first.text

            # Same email fails on the unique constraint; the claim made during
            # validation must roll back with the failed user insert.
            second = await _register(http, "dup@example.com", "dup-code")
            assert second.status_code == 409

        async with app.state.db.session_factory() as session:
            stored = await session.scalar(
                select(Invite).where(Invite.code_hash == hash_code("dup-code"))
            )
            assert stored is not None
            assert stored.used_count == 1  # unchanged: the failed claim was undone

        # The invite is therefore still usable by another account.
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            other = await _register(http, "dup-other@example.com", "dup-code")
            assert other.status_code == 201, other.text
    finally:
        await app.state.db.dispose()


async def test_last_use_cannot_be_over_consumed(tmp_path) -> None:
    app = _app(tmp_path)
    await app.state.db.create_all()
    await _seed_invite(app, code="last-code", max_uses=1)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            # The single use is consumed by the first registrant.
            first = await _register(http, "first@example.com", "last-code")
            assert first.status_code == 201, first.text

            # A second registrant must not steal the (already consumed) last
            # use even though the row still matches by code hash.
            second = await _register(http, "second@example.com", "last-code")
            assert second.status_code == 403

        async with app.state.db.session_factory() as session:
            stored = await session.scalar(
                select(Invite).where(Invite.code_hash == hash_code("last-code"))
            )
            assert stored is not None
            assert stored.used_count == 1
    finally:
        await app.state.db.dispose()
