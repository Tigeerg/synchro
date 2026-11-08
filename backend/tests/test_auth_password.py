from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.models.user import RefreshSession
from tests.conftest import PASSWORD


async def test_change_password_success_and_old_password_stops_working(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/auth/password",
        headers=owner["headers"],
        json={"current_password": PASSWORD, "new_password": "brand-new-secret-2"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"access_token", "refresh_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer"

    # Old password no longer works.
    old_login = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}
    )
    assert old_login.status_code == 401

    # New password works.
    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "brand-new-secret-2"},
    )
    assert new_login.status_code == 200


async def test_change_password_with_wrong_current_is_rejected(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/auth/password",
        headers=owner["headers"],
        json={"current_password": "not-the-current-password", "new_password": "brand-new-secret-2"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "authentication_error"


async def test_change_password_with_weak_new_password_is_rejected(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/auth/password",
        headers=owner["headers"],
        json={"current_password": PASSWORD, "new_password": "short"},
    )
    assert response.status_code == 422


async def test_change_password_requires_authentication(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "brand-new-secret-2"},
    )
    assert response.status_code == 401


async def test_change_password_revokes_old_refresh_and_access_tokens(
    client: httpx.AsyncClient, owner: dict
) -> None:
    old_refresh = owner["tokens"]["refresh_token"]
    old_access = owner["tokens"]["access_token"]

    response = await client.post(
        "/api/v1/auth/password",
        headers=owner["headers"],
        json={"current_password": PASSWORD, "new_password": "brand-new-secret-2"},
    )
    assert response.status_code == 200
    body = response.json()

    # Old refresh token is revoked after the change.
    old_refresh_attempt = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert old_refresh_attempt.status_code == 401

    # Old access token was invalidated too (refresh_version bumped).
    old_access_attempt = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"}
    )
    assert old_access_attempt.status_code == 401

    # The newly issued tokens work.
    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me.status_code == 200

    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}
    )
    assert refreshed.status_code == 200


async def test_login_cleans_up_expired_and_old_revoked_sessions(
    client: httpx.AsyncClient, app, owner: dict
) -> None:
    user_id = uuid.UUID(owner["user"]["id"])
    now = datetime.now(UTC)
    async with app.state.db.session_factory() as session:
        session.add_all(
            [
                RefreshSession(
                    user_id=user_id,
                    jti="expired-1",
                    expires_at=now - timedelta(days=5),
                    created_at=now - timedelta(days=40),
                ),
                RefreshSession(
                    user_id=user_id,
                    jti="revoked-old",
                    expires_at=now + timedelta(days=10),
                    revoked_at=now - timedelta(days=45),
                    created_at=now - timedelta(days=60),
                ),
                RefreshSession(
                    user_id=user_id,
                    jti="active-keep",
                    expires_at=now + timedelta(days=10),
                    created_at=now,
                ),
            ]
        )
        await session.commit()

    login = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200

    async with app.state.db.session_factory() as session:
        rows = await session.execute(
            select(RefreshSession.jti).where(RefreshSession.user_id == user_id)
        )
        jtis = [row for row in rows.scalars()]
    assert "expired-1" not in jtis
    assert "revoked-old" not in jtis
    assert "active-keep" in jtis
