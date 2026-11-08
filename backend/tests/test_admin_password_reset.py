from __future__ import annotations

import uuid

import httpx

from app.models.user import User
from tests.conftest import PASSWORD, register_second_user


async def test_owner_reset_generates_password_and_revokes_session(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    second = await register_second_user(client)
    user_id = uuid.UUID(second["user"]["id"])

    response = await client.post(
        f"/api/v1/admin/users/{user_id}/password",
        json={},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"email", "password"}
    assert body["email"] == "second@example.com"
    new_password = body["password"]
    assert len(new_password) == 16

    # Old password no longer works after the reset.
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": PASSWORD},
    )
    assert old_login.status_code == 401

    # The generated password works.
    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": new_password},
    )
    assert new_login.status_code == 200

    # refresh_version was bumped to revoke every old session.
    async with app.state.db.session_factory() as session:
        stored = await session.get(User, user_id)
        assert stored is not None
        assert stored.refresh_version > 0


async def test_owner_sets_custom_password(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    user_id = second["user"]["id"]
    custom = "owner-supplied-secret-1"

    response = await client.post(
        f"/api/v1/admin/users/{user_id}/password",
        json={"new_password": custom},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["email"] == "second@example.com"
    assert body["password"] == custom

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": custom},
    )
    assert login.status_code == 200


async def test_owner_short_password_is_rejected(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.post(
        f"/api/v1/admin/users/{second['user']['id']}/password",
        json={"new_password": "short"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_non_owner_is_forbidden(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.post(
        f"/api/v1/admin/users/{owner['user']['id']}/password",
        json={},
        headers=second["headers"],
    )
    assert response.status_code == 403


async def test_unknown_user_returns_404(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/admin/users/00000000-0000-0000-0000-000000000000/password",
        json={},
        headers=owner["headers"],
    )
    assert response.status_code == 404
