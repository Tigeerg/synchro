from __future__ import annotations

import asyncio

import httpx
import pytest

from app.core.config import Settings
from app.services import web_search as web_search_service
from app.services.client_search import (
    client_search_service,
    sanitize_client_results,
)
from app.services.web_search import WebSearchError, run_web_search_for_user
from tests.conftest import TEST_SECRET

CLAIM = "/api/v1/client-search/claim"
RESULT = "/api/v1/client-search/{}/result"


@pytest.fixture(autouse=True)
def _reset_client_search() -> None:
    client_search_service.reset()
    yield
    client_search_service.reset()


def _settings(**overrides: object) -> Settings:
    base = {
        "environment": "test",
        "jwt_secret": TEST_SECRET,
        "web_search_provider": "searxng",
        "searxng_url": "http://searxng:8080",
        "web_search_enrich_pages": 0,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_sanitize_client_results_bounds_untrusted_payload() -> None:
    cleaned = sanitize_client_results(
        [
            {"title": "  A  ", "url": "https://a.example/x", "snippet": "  text  "},
            {"title": "bad", "url": "javascript:alert(1)", "snippet": "x"},
            {"title": "no-url", "snippet": "x"},
            "not-a-dict",
            {"title": "Long", "url": "https://b.example", "snippet": "y" * 5000},
        ]
    )
    assert [item["url"] for item in cleaned] == ["https://a.example/x", "https://b.example"]
    assert cleaned[0] == {"title": "A", "url": "https://a.example/x", "snippet": "text"}
    assert len(cleaned[1]["snippet"]) == 1500


async def test_request_returns_none_immediately_without_active_client() -> None:
    assert await client_search_service.request("u1", "q", 5, 0.5) is None
    assert client_search_service.pending_count("u1") == 0


async def test_claim_receives_task_and_submit_resolves_request() -> None:
    claim = asyncio.create_task(client_search_service.claim("u1", 1.0))
    await asyncio.sleep(0.15)
    request = asyncio.create_task(client_search_service.request("u1", "query", 4, 1.0))
    task = await claim
    assert task is not None
    assert task["query"] == "query"
    assert task["limit"] == 4
    assert client_search_service.submit(
        "u1",
        task["id"],
        [{"title": "T", "url": "https://example.com", "snippet": "S"}],
    )
    assert await request == [{"title": "T", "url": "https://example.com", "snippet": "S"}]


async def test_request_times_out_when_client_does_not_submit() -> None:
    client_search_service.mark_seen("u1")
    assert await client_search_service.request("u1", "query", 4, 0.15) is None
    assert client_search_service.pending_count("u1") == 0


async def test_claim_endpoint_and_result_endpoint_roundtrip(
    client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    user_id = owner["user"]["id"]
    empty = await client.post(CLAIM, json={"wait_seconds": 0}, headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"task": None}

    request_task = asyncio.create_task(
        client_search_service.request(user_id, "forklift seatbelt", 3, 2.0)
    )
    for _ in range(50):
        if client_search_service.pending_count(user_id):
            break
        await asyncio.sleep(0.02)

    claimed = await client.post(CLAIM, json={"wait_seconds": 1.0}, headers=headers)
    assert claimed.status_code == 200
    task = claimed.json()["task"]
    assert task["query"] == "forklift seatbelt"

    submitted = await client.post(
        RESULT.format(task["id"]),
        json={
            "results": [
                {"title": "Vendor", "url": "https://vendor.example", "snippet": "Interlock kit"}
            ]
        },
        headers=headers,
    )
    assert submitted.status_code == 200
    assert submitted.json() == {"accepted": True}
    assert await request_task == [
        {"title": "Vendor", "url": "https://vendor.example", "snippet": "Interlock kit"}
    ]

    missing = await client.post(RESULT.format("missing-id"), json={"results": []}, headers=headers)
    assert missing.status_code == 404


async def test_client_search_endpoints_require_auth(client: httpx.AsyncClient) -> None:
    response = await client.post(CLAIM, json={"wait_seconds": 0})
    assert response.status_code == 401


async def test_run_web_search_for_user_falls_back_to_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_server(settings: Settings, query: str, limit: int):
        raise WebSearchError("provider unavailable")

    calls: list[tuple[str, str, int]] = []

    async def fake_client_request(user_id: str, query: str, limit: int, timeout_seconds: float):
        calls.append((user_id, query, limit))
        return [{"title": "Browser", "url": "https://b.example", "snippet": "ok"}]

    monkeypatch.setattr(web_search_service, "run_web_search", fail_server)
    monkeypatch.setattr(client_search_service, "request", fake_client_request)
    results = await run_web_search_for_user(_settings(), "query", 5, user_id="u1")
    assert results == [{"title": "Browser", "url": "https://b.example", "snippet": "ok"}]
    assert calls == [("u1", "query", 5)]


async def test_run_web_search_for_user_keeps_server_result_without_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = [{"title": "Server", "url": "https://s.example", "snippet": "ok"}]

    async def ok_server(settings: Settings, query: str, limit: int):
        return server

    async def should_not_call(*args, **kwargs):
        raise AssertionError("client search must not be called")

    monkeypatch.setattr(web_search_service, "run_web_search", ok_server)
    monkeypatch.setattr(client_search_service, "request", should_not_call)
    assert await run_web_search_for_user(_settings(), "q", 5, user_id="u1") == server


async def test_run_web_search_for_user_raises_original_error_when_client_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_server(settings: Settings, query: str, limit: int):
        raise WebSearchError("provider unavailable")

    async def no_client(user_id: str, query: str, limit: int, timeout_seconds: float):
        return None

    monkeypatch.setattr(web_search_service, "run_web_search", fail_server)
    monkeypatch.setattr(client_search_service, "request", no_client)
    with pytest.raises(WebSearchError, match="provider unavailable"):
        await run_web_search_for_user(_settings(), "q", 5, user_id="u1")


async def test_client_search_can_be_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_server(settings: Settings, query: str, limit: int):
        raise WebSearchError("provider unavailable")

    async def should_not_call(*args, **kwargs):
        raise AssertionError("client search must be disabled")

    monkeypatch.setattr(web_search_service, "run_web_search", fail_server)
    monkeypatch.setattr(client_search_service, "request", should_not_call)
    with pytest.raises(WebSearchError):
        await run_web_search_for_user(_settings(client_search_enabled=False), "q", 5, user_id="u1")
