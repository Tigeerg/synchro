from __future__ import annotations

import httpx

ROOT_HEALTH = "/health"
API_HEALTH = "/api/v1/health"
BOTH = (ROOT_HEALTH, API_HEALTH)


async def _seed_platform_provider(app, **values) -> str:
    from app.models.platform_provider import PlatformProvider

    async with app.state.db.session_factory() as session:
        provider = PlatformProvider(
            name=values.get("name", "Серверный"),
            kind=values.get("kind", "openai_compatible"),
            base_url=values.get("base_url", "https://x"),
            api_key_encrypted=values.get("api_key_encrypted", "x"),
            default_model=values.get("default_model", "deepseek-v4.1-flash"),
            enabled=values.get("enabled", True),
            models=values.get("models", ["deepseek-v4.1-flash"]),
        )
        session.add(provider)
        await session.commit()
        await session.refresh(provider)
        return str(provider.id)


async def test_health_shape_both_endpoints(client: httpx.AsyncClient) -> None:
    # No platform provider configured -> env fallback on both endpoints.
    for path in BOTH:
        response = await client.get(path)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"status", "version", "environment", "provider", "provider_source"}
        assert body["status"] == "ok"
        assert body["provider"] == "mock"
        assert body["provider_source"] == "env"


async def test_health_platform_provider_both_endpoints(client: httpx.AsyncClient, app) -> None:
    provider_id = await _seed_platform_provider(
        app,
        name="Серверный",
        kind="openai_compatible",
        base_url="https://x",
        api_key_encrypted="x",
        default_model="deepseek-v4.1-flash",
        enabled=True,
    )
    assert provider_id

    for path in BOTH:
        response = await client.get(path)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "ok"
        assert body["provider"] == "openai_compatible"
        assert body["provider_source"] == "platform"
        if path == ROOT_HEALTH:
            assert "api_key" not in response.text


async def test_health_disabled_provider_uses_env(client: httpx.AsyncClient, app) -> None:
    await _seed_platform_provider(app, enabled=False)

    for path in BOTH:
        response = await client.get(path)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["provider"] == "mock"
        assert body["provider_source"] == "env"
