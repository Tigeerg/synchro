from __future__ import annotations

import httpx
from pydantic import SecretStr

from app.services.errors import ServiceError
from app.services.provider_billing import (
    fetch_usage,
)
from tests.conftest import register_second_user
from tests.test_provider_profiles import create_profile, enable_secrets

SECRETS_KEY = "provider-secrets-key-at-least-32-characters"


def _usage_payload() -> dict:
    return {
        "object": "usage",
        "period": {
            "from": "2026-10-14T00:00:00.000Z",
            "to": "2026-11-12T12:00:00.000Z",
            "timezone": "UTC",
            "preset": "30d",
        },
        "group_by": ["model"],
        "totals": {
            "requests": 194,
            "cost_rub": 133.25652,
            "tool_cost_rub": 0.22,
            "log_cost_rub": 0,
            "cache_savings_rub": 4.83,
            "discount_savings_rub": 0,
            "avg_duration_ms": 10762,
            "usage": {
                "prompt_tokens": 934128,
                "completion_tokens": 253108,
                "cached_tokens": 369280,
                "cache_write_tokens": 0,
                "reasoning_tokens": 146863,
                "image_output_tokens": 0,
                "web_search_requests": 0,
            },
        },
        "data": [
            {
                "model": "gpt-image-2.6-flare",
                "requests": 11,
                "cost_rub": 66.9852,
                "usage": {"prompt_tokens": 0, "completion_tokens": 0},
            },
            {
                "model": "deepseek-v4.1-flash",
                "requests": 60,
                "cost_rub": 30.04,
                "usage": {"prompt_tokens": 471837, "completion_tokens": 153969},
            },
        ],
    }


def _transport(payload: dict | None = None, *, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload if payload is not None else _usage_payload())

    return httpx.MockTransport(handler)


async def _make_owner_profile(app, client, owner: dict) -> str:
    """Create an enabled AITunnel profile owned by the owner, return its id."""
    enable_secrets(app, SECRETS_KEY)
    created = await create_profile(
        client,
        owner["headers"],
        name="AITunnel owner",
        base_url="https://api.aitunnel.ru/v1",
        models=["model-a"],
        default_model="model-a",
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def test_fetch_usage_parses_totals_and_data() -> None:
    import asyncio

    from app.core.config import Settings

    settings = Settings(
        environment="test",
        secrets_key=SecretStr(SECRETS_KEY),
    )
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=_usage_payload())

    result = asyncio.run(
        fetch_usage(
            settings,
            api_key="sk-aitunnel-xxxx",
            base_url="https://api.aitunnel.ru/v1",
            period="30d",
            group_by="model",
            timezone="UTC",
            transport=httpx.MockTransport(handler),
        )
    )

    assert str(captured[0].url).startswith("https://api.aitunnel.ru/v1/aitunnel/usage")
    assert captured[0].headers["authorization"] == "Bearer sk-aitunnel-xxxx"
    assert result["period"]["preset"] == "30d"
    assert result["totals"]["requests"] == 194
    assert round(result["totals"]["cost_rub"], 2) == 133.26
    assert len(result["data"]) == 2
    assert result["data"][0]["model"] == "gpt-image-2.6-flare"


def test_fetch_usage_401_raises_service_error() -> None:
    import asyncio

    import pytest

    from app.core.config import Settings

    settings = Settings(environment="test", secrets_key=SecretStr(SECRETS_KEY))
    with pytest.raises(ServiceError) as exc:
        asyncio.run(
            fetch_usage(
                settings,
                api_key="sk-aitunnel-xxxx",
                base_url="https://api.aitunnel.ru/v1",
                period="30d",
                group_by="model",
                timezone="UTC",
                transport=_transport(status=401),
            )
        )
    assert exc.value.status_code == 502


async def test_refresh_requires_auth(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/admin/provider-billing/refresh")
    assert response.status_code == 401


async def test_refresh_forbids_non_owner(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.post(
        "/api/v1/admin/provider-billing/refresh", headers=second["headers"]
    )
    assert response.status_code == 403


async def test_refresh_without_aitunnel_profile(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    app.state.provider_billing_transport = _transport()
    response = await client.post("/api/v1/admin/provider-billing/refresh", headers=owner["headers"])
    assert response.status_code == 422


async def test_refresh_stores_snapshot_and_returns_it(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    profile_id = await _make_owner_profile(app, client, owner)
    app.state.provider_billing_transport = _transport()

    response = await client.post(
        "/api/v1/admin/provider-billing/refresh",
        json={"period": "30d", "group_by": "model"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["provider_profile_id"] == profile_id
    assert round(float(body["cost_rub"]), 2) == 133.26
    assert body["requests"] == 194
    assert body["period_preset"] == "30d"

    # persisted
    listed = await client.get("/api/v1/admin/provider-billing", headers=owner["headers"])
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert round(float(items[0]["cost_rub"]), 2) == 133.26


async def test_list_requires_auth(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/admin/provider-billing")).status_code == 401


async def test_list_forbids_non_owner(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    assert (
        await client.get("/api/v1/admin/provider-billing", headers=second["headers"])
    ).status_code == 403


async def test_list_empty_for_owner(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/admin/provider-billing", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


async def test_invalid_group_by_rejected(app, client: httpx.AsyncClient, owner: dict) -> None:
    await _make_owner_profile(app, client, owner)
    app.state.provider_billing_transport = _transport()
    response = await client.post(
        "/api/v1/admin/provider-billing/refresh",
        json={"period": "30d", "group_by": "week"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_fetch_rejects_double_period_and_from(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    await _make_owner_profile(app, client, owner)
    app.state.provider_billing_transport = _transport()
    response = await client.post(
        "/api/v1/admin/provider-billing/refresh",
        json={"period": "30d", "from": "2026-10-01"},
        headers=owner["headers"],
    )
    assert response.status_code == 422
