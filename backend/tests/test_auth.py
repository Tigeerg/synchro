from __future__ import annotations

import httpx

from app.core.config import Settings
from app.main import create_app
from tests.conftest import PASSWORD, TEST_SECRET


async def test_health_endpoints(client: httpx.AsyncClient) -> None:
    root = await client.get("/health")
    assert root.status_code == 200
    assert root.json()["status"] == "ok"

    database = await client.get("/api/v1/health/db")
    assert database.status_code == 200
    assert database.json() == {"status": "ok"}

    traced = await client.get("/health", headers={"X-Request-ID": "test-request-id"})
    assert traced.headers["X-Request-ID"] == "test-request-id"


async def test_register_login_and_me(client: httpx.AsyncClient) -> None:
    registered = await client.post(
        "/api/v1/auth/register",
        json={"email": "Owner@Example.com", "password": PASSWORD},
    )
    assert registered.status_code == 201
    body = registered.json()
    assert body["user"]["email"] == "owner@example.com"
    assert body["tokens"]["token_type"] == "bearer"

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {body['tokens']['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "owner@example.com"

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200


async def test_locale_is_stored_and_updated(client: httpx.AsyncClient) -> None:
    registered = await client.post(
        "/api/v1/auth/register",
        json={"email": "locale@example.com", "password": PASSWORD, "locale": "en"},
    )
    assert registered.status_code == 201
    body = registered.json()
    assert body["user"]["locale"] == "en"
    headers = {"Authorization": f"Bearer {body['tokens']['access_token']}"}

    updated = await client.patch(
        "/api/v1/auth/me/preferences",
        headers=headers,
        json={"locale": "ru"},
    )
    assert updated.status_code == 200
    assert updated.json()["locale"] == "ru"

    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["locale"] == "ru"


async def test_preferences_reject_unsupported_locale(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.patch(
        "/api/v1/auth/me/preferences",
        headers=owner["headers"],
        json={"locale": "de"},
    )
    assert response.status_code == 422


async def test_preferences_require_authentication(client: httpx.AsyncClient) -> None:
    response = await client.patch("/api/v1/auth/me/preferences", json={"locale": "en"})
    assert response.status_code == 401


async def test_registration_rejects_unsupported_locale(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "bad-locale@example.com", "password": PASSWORD, "locale": "de"},
    )
    assert response.status_code == 422


async def test_duplicate_registration_conflicts(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": PASSWORD},
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


async def test_login_with_wrong_password_is_rejected(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "not-the-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "invalid email or password"


async def test_refresh_and_logout_revoke_access(client: httpx.AsyncClient, owner: dict) -> None:
    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": owner["tokens"]["refresh_token"]},
    )
    assert refreshed.status_code == 200
    new_access = refreshed.json()["access_token"]

    logout = await client.post("/api/v1/auth/logout", headers=owner["headers"])
    assert logout.status_code == 204

    rejected = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}
    )
    assert rejected.status_code == 401


async def test_missing_token_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/conversations")
    assert response.status_code == 401
    assert response.json()["code"] == "authentication_error"


async def test_registration_closes_after_first_owner(tmp_path) -> None:
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'closed.db'}",
        jwt_secret=TEST_SECRET,
        allow_registration=False,
        default_model="test-model",
        available_models="test-model",
    )
    application = create_app(settings)
    await application.state.db.create_all()
    transport = httpx.ASGITransport(app=application)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            first = await http.post(
                "/api/v1/auth/register",
                json={"email": "first@example.com", "password": PASSWORD},
            )
            assert first.status_code == 201

            second = await http.post(
                "/api/v1/auth/register",
                json={"email": "second@example.com", "password": PASSWORD},
            )
            assert second.status_code == 403
    finally:
        await application.state.db.dispose()
