from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from app.core.config import Settings
from app.core.rate_limit import SCOPE_LOGIN, InMemoryRateLimiter, rate_limit_key
from app.main import create_app
from tests.conftest import PASSWORD, TEST_SECRET

ATTEMPTS = 3
WINDOW = 100


def _make_app(tmp_path: object, *, attempts: int = ATTEMPTS, window: int = WINDOW):
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'rate.db'}",
        jwt_secret=TEST_SECRET,
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model",
        auth_rate_limit_attempts=attempts,
        auth_rate_limit_window_seconds=window,
    )
    return create_app(settings)


async def _register(client: httpx.AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text


@pytest.fixture
async def rate_app(tmp_path) -> AsyncIterator:
    app = _make_app(tmp_path)
    await app.state.db.create_all()
    yield app
    await app.state.db.dispose()


@pytest.fixture
async def rate_client(rate_app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=rate_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def test_login_attempts_within_limit_are_allowed(rate_client: httpx.AsyncClient) -> None:
    await _register(rate_client, "owner@example.com")
    for _ in range(ATTEMPTS):
        response = await rate_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "wrong"},
        )
        assert response.status_code == 401


async def test_login_over_limit_returns_429_with_retry_after(
    rate_client: httpx.AsyncClient,
) -> None:
    await _register(rate_client, "owner@example.com")
    for _ in range(ATTEMPTS):
        # Consume the budget with wrong-credential attempts; a 401 must not
        # reveal whether the account exists (unchanged response).
        await rate_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "wrong"},
        )
    blocked = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) >= 1


async def test_successful_login_resets_the_counter(rate_client: httpx.AsyncClient) -> None:
    await _register(rate_client, "owner@example.com")
    wrong = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "wrong"},
    )
    assert wrong.status_code == 401

    ok = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": PASSWORD},
    )
    assert ok.status_code == 200

    # After the reset a fresh full budget remains: 3 more failures then blocked.
    for _ in range(ATTEMPTS):
        response = await rate_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "wrong"},
        )
        assert response.status_code == 401
    blocked = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429


async def test_rate_limit_window_expires(tmp_path) -> None:
    app = _make_app(tmp_path, attempts=1, window=WINDOW)
    await app.state.db.create_all()
    clock = [0.0]
    app.state.rate_limiter.set_clock(lambda: clock[0])
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            await _register(http, "owner@example.com")
            clock[0] = 0.0
            first = await http.post(
                "/api/v1/auth/login",
                json={"email": "owner@example.com", "password": "wrong"},
            )
            assert first.status_code == 401

            clock[0] = 1.0
            blocked = await http.post(
                "/api/v1/auth/login",
                json={"email": "owner@example.com", "password": "wrong"},
            )
            assert blocked.status_code == 429

            clock[0] = float(WINDOW) + 1.0  # the recorded attempt has aged out
            allowed = await http.post(
                "/api/v1/auth/login",
                json={"email": "owner@example.com", "password": "wrong"},
            )
            assert allowed.status_code == 401
    finally:
        await app.state.db.dispose()


async def test_different_usernames_do_not_share_a_budget(rate_client: httpx.AsyncClient) -> None:
    await _register(rate_client, "a@example.com")
    await _register(rate_client, "b@example.com")
    for _ in range(ATTEMPTS):
        await rate_client.post(
            "/api/v1/auth/login",
            json={"email": "a@example.com", "password": "wrong"},
        )
    blocked = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429

    # The other account on the same IP is unaffected and a correct login works.
    other = await rate_client.post(
        "/api/v1/auth/login",
        json={"email": "b@example.com", "password": PASSWORD},
    )
    assert other.status_code == 200


def test_different_ips_do_not_share_a_budget() -> None:
    limiter = InMemoryRateLimiter(max_attempts=2, window_seconds=WINDOW)
    key_a = rate_limit_key(SCOPE_LOGIN, "1.2.3.4", "x@example.com")
    key_b = rate_limit_key(SCOPE_LOGIN, "5.6.7.8", "x@example.com")
    assert limiter.check(key_a) == (True, 0)
    assert limiter.check(key_a) == (True, 0)
    allowed, _retry = limiter.check(key_a)
    assert allowed is False  # IP A exhausted
    assert limiter.check(key_b) == (True, 0)  # IP B still has its own budget


async def test_register_is_limited(rate_client: httpx.AsyncClient) -> None:
    for i in range(ATTEMPTS):
        response = await rate_client.post(
            "/api/v1/auth/register",
            json={"email": f"u{i}@example.com", "password": PASSWORD},
        )
        assert response.status_code == 201
    blocked = await rate_client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.com", "password": PASSWORD},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


async def test_refresh_is_limited(rate_client: httpx.AsyncClient) -> None:
    await _register(rate_client, "owner@example.com")
    for _ in range(ATTEMPTS):
        response = await rate_client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": "totally.invalid.token"},
        )
        assert response.status_code == 401
    blocked = await rate_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": "totally.invalid.token"},
    )
    assert blocked.status_code == 429
