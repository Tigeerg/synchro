from __future__ import annotations

import base64
import json
from urllib.parse import unquote

import httpx
import pytest

from app.core.config import Settings
from app.services.web_search import (
    WebSearchError,
    _decode_yandex_results,
    _parse_searxng_results,
    run_web_search,
)
from tests.conftest import TEST_SECRET

_XML = """<?xml version="1.0" encoding="utf-8"?>
<yandexsearch version="1.0"><response><results><grouping><group>
<doc>
  <url>https://example.com/a</url>
  <title>Заголовок <hlword>А</hlword></title>
  <passages><passage>Фрагмент текста</passage></passages>
</doc>
<doc>
  <url>https://example.com/b</url>
  <title>Второй</title>
</doc>
</group></grouping></results></response></yandexsearch>"""


def _settings(**overrides: object) -> Settings:
    base = {
        "environment": "test",
        "jwt_secret": TEST_SECRET,
        "web_search_provider": "yandex",
        "yandex_tts_api_key": "search-key",
        "yandex_tts_folder_id": "folder-1",
        # Page enrichment makes real network calls; unit tests opt in explicitly.
        "web_search_enrich_pages": 0,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


# --- Firecrawl provider ---------------------------------------------------


def test_parse_firecrawl_results_dict_and_list_shapes() -> None:
    from app.services.web_search import _parse_firecrawl_results

    payload = {
        "success": True,
        "data": {
            "web": [
                {
                    "url": "https://a.example",
                    "title": "A",
                    "description": "описание",
                },
                {"url": "https://b.example", "title": "B"},
                {"url": "", "title": "skip"},
            ]
        },
    }
    results = _parse_firecrawl_results(payload, 5)
    assert [r["url"] for r in results] == ["https://a.example", "https://b.example"]
    assert results[0]["snippet"] == "описание"

    legacy = {"success": True, "data": [{"url": "https://c.example", "title": "C"}]}
    assert [r["url"] for r in _parse_firecrawl_results(legacy, 5)] == ["https://c.example"]

    long_highlight = {
        "success": True,
        "data": {"web": [{"url": "https://d.example", "title": "D", "description": "x" * 2000}]},
    }
    parsed = _parse_firecrawl_results(long_highlight, 5)
    assert len(parsed[0]["snippet"]) == 1500


async def test_run_web_search_firecrawl_without_key_sends_no_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "web": [
                        {
                            "url": "https://ex.org",
                            "title": "Ex",
                            "description": "сниппет",
                        }
                    ]
                },
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="firecrawl")
    try:
        results = await run_web_search(settings, "Samsara seatbelt", 4, client=client)
    finally:
        await client.aclose()
    assert results == [{"title": "Ex", "url": "https://ex.org", "snippet": "сниппет"}]
    assert seen["url"] == "https://api.firecrawl.dev/v2/search"
    assert seen["auth"] is None
    body = json.loads(seen["body"])
    assert body["query"] == "Samsara seatbelt"
    assert body["limit"] == 4
    assert body["sources"] == ["web"]


async def test_run_web_search_firecrawl_with_key_sends_bearer() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.firecrawl.dev":
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"success": True, "data": {"web": []}})
        return httpx.Response(200, json={"results": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(
        web_search_provider="firecrawl",
        firecrawl_api_key="fc-test-key",
    )
    try:
        results = await run_web_search(settings, "q", 3, client=client)
    finally:
        await client.aclose()
    assert results == []
    assert seen["auth"] == "Bearer fc-test-key"


async def test_run_web_search_firecrawl_retries_429_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, text="rate limit")
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {"web": [{"url": "https://ex.org", "title": "Ex"}]},
            },
        )

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="firecrawl")
    try:
        results = await run_web_search(settings, "q", 3, client=client)
    finally:
        await client.aclose()
    assert calls["n"] == 2
    assert [r["url"] for r in results] == ["https://ex.org"]


async def test_run_web_search_firecrawl_persistent_429_says_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"firecrawl": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.firecrawl.dev":
            calls["firecrawl"] += 1
        return httpx.Response(429, text="rate limit")

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="firecrawl", searxng_url="")
    try:
        with pytest.raises(WebSearchError, match="temporarily unavailable"):
            await run_web_search(settings, "q", 3, client=client)
    finally:
        await client.aclose()
    assert calls["firecrawl"] == 2


async def test_run_web_search_firecrawl_429_falls_back_to_searxng(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "api.firecrawl.dev":
            return httpx.Response(429, text="rate limit")
        if request.url.host == "searxng":
            return httpx.Response(
                200,
                json={"results": [{"url": "https://ex.org", "title": "Ex", "content": "текст"}]},
            )
        return httpx.Response(200, json={"query": {"search": []}})

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="firecrawl", searxng_url="http://searxng:8080")
    try:
        results = await run_web_search(settings, "q", 3, client=client)
    finally:
        await client.aclose()
    assert results == [{"title": "Ex", "url": "https://ex.org", "snippet": "текст"}]
    assert "api.firecrawl.dev" in hosts
    assert "searxng" in hosts


def test_firecrawl_provider_is_ready_without_api_key() -> None:
    assert _settings(web_search_provider="firecrawl").web_search_ready is True
    assert (
        _settings(web_search_enabled=False, web_search_provider="firecrawl").web_search_ready
        is False
    )


# --- Yandex provider ------------------------------------------------------


def test_decode_yandex_results_parses_docs() -> None:
    raw = base64.b64encode(_XML.encode()).decode()
    results = _decode_yandex_results(raw, 5)
    assert len(results) == 2
    assert results[0]["url"] == "https://example.com/a"
    assert "Заголовок" in results[0]["title"] and "А" in results[0]["title"]
    assert results[0]["snippet"] == "Фрагмент текста"
    assert results[1]["title"] == "Второй"
    assert results[1]["snippet"] == ""


def test_decode_yandex_results_respects_limit() -> None:
    raw = base64.b64encode(_XML.encode()).decode()
    assert len(_decode_yandex_results(raw, 1)) == 1


def test_decode_yandex_results_handles_garbage() -> None:
    assert _decode_yandex_results("", 5) == []
    assert _decode_yandex_results("not-base64!!", 5) == []


async def test_run_web_search_yandex_returns_results() -> None:
    raw = base64.b64encode(_XML.encode()).decode()
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read().decode()
        return httpx.Response(200, json={"rawData": raw})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        results = await run_web_search(_settings(), "яндекс облако", 3, client=client)
    finally:
        await client.aclose()

    assert [r["url"] for r in results] == ["https://example.com/a", "https://example.com/b"]
    assert seen["auth"] == "Api-Key search-key"
    assert "яндекс облако" in seen["body"]
    assert "FORMAT_XML" in seen["body"]


async def test_run_web_search_yandex_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="boom")

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(WebSearchError):
            await run_web_search(_settings(), "q", 5, client=client)
    finally:
        await client.aclose()
    assert calls["n"] == 2


async def test_run_web_search_yandex_retries_429_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = base64.b64encode(_XML.encode()).decode()
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, text="rate limit")
        return httpx.Response(200, json={"rawData": raw})

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        results = await run_web_search(_settings(), "q", 3, client=client)
    finally:
        await client.aclose()
    assert calls["n"] == 2
    assert len(results) == 2


async def test_run_web_search_yandex_does_not_retry_client_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, text="bad request")

    monkeypatch.setattr("app.services.web_search._SEARCH_RETRY_DELAY_SECONDS", 0.0)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(WebSearchError):
            await run_web_search(_settings(), "q", 5, client=client)
    finally:
        await client.aclose()
    assert calls["n"] == 1


# --- SearXNG provider -----------------------------------------------------


def test_parse_searxng_results() -> None:
    payload = {
        "results": [
            {"url": "https://a.example", "title": "A", "content": "первый"},
            {"url": "https://b.example", "title": "B", "content": "второй"},
            {"url": "", "title": "no url", "content": "skip"},
        ]
    }
    results = _parse_searxng_results(payload, 5)
    assert [r["url"] for r in results] == ["https://a.example", "https://b.example"]
    assert results[0]["snippet"] == "первый"


def test_parse_searxng_results_respects_limit() -> None:
    payload = {"results": [{"url": f"https://x/{i}"} for i in range(5)]}
    assert len(_parse_searxng_results(payload, 2)) == 2


async def test_run_web_search_searxng_returns_results() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={"results": [{"url": "https://ex.org", "title": "Ex", "content": "текст"}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="searxng", searxng_url="http://searxng:8080")
    try:
        results = await run_web_search(settings, "запрос", 4, client=client)
    finally:
        await client.aclose()

    assert results == [{"title": "Ex", "url": "https://ex.org", "snippet": "текст"}]
    assert "format=json" in seen["url"] and "q=" in seen["url"]


async def test_searxng_results_are_enriched_with_page_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, int]] = []

    async def fake_excerpt(url: str, max_chars: int, timeout_seconds: float) -> str:
        seen.append((url, max_chars))
        return (
            "Полезный текст страницы про ремни" if "a.example" in url or "b.example" in url else ""
        )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://a.example", "title": "A", "content": "короткий"},
                    {"url": "https://b.example", "title": "B", "content": "второй"},
                    {"url": "https://c.example", "title": "C", "content": "третий"},
                ]
            },
        )

    monkeypatch.setattr("app.services.web_search._fetch_page_excerpt", fake_excerpt)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(
        web_search_provider="searxng",
        searxng_url="http://searxng:8080",
        web_search_enrich_pages=2,
        web_search_enrich_chars=700,
    )
    try:
        results = await run_web_search(settings, "q", 5, client=client)
    finally:
        await client.aclose()
    assert seen == [("https://a.example", 700), ("https://b.example", 700)]
    assert "Фрагмент страницы:" in results[0]["snippet"]
    assert "Полезный текст страницы" in results[0]["snippet"]
    assert "Фрагмент страницы:" in results[1]["snippet"]
    assert results[2]["snippet"] == "третий"


async def test_searxng_enrichment_failure_keeps_original_snippet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_excerpt(url: str, max_chars: int, timeout_seconds: float) -> str:
        return ""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"results": [{"url": "https://a.example", "title": "A", "content": "сниппет"}]},
        )

    monkeypatch.setattr("app.services.web_search._fetch_page_excerpt", fake_excerpt)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(
        web_search_provider="searxng",
        searxng_url="http://searxng:8080",
        web_search_enrich_pages=2,
    )
    try:
        results = await run_web_search(settings, "q", 5, client=client)
    finally:
        await client.aclose()
    assert results == [{"title": "A", "url": "https://a.example", "snippet": "сниппет"}]


async def test_searxng_unresponsive_engines_raise_instead_of_empty() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "searxng":
            return httpx.Response(
                200,
                json={
                    "results": [],
                    "unresponsive_engines": [["duckduckgo", "timeout"]],
                },
            )
        return httpx.Response(200, json={"query": {"search": []}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="searxng", searxng_url="http://searxng:8080")
    try:
        with pytest.raises(WebSearchError, match="temporarily unavailable"):
            await run_web_search(settings, "q", 3, client=client)
    finally:
        await client.aclose()


async def test_searxng_empty_without_failures_returns_empty() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "searxng":
            return httpx.Response(200, json={"results": [], "unresponsive_engines": []})
        return httpx.Response(200, json={"query": {"search": []}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="searxng", searxng_url="http://searxng:8080")
    try:
        assert await run_web_search(settings, "q", 3, client=client) == []
    finally:
        await client.aclose()


async def test_run_web_search_not_configured() -> None:
    settings = _settings(web_search_provider="none")
    with pytest.raises(WebSearchError):
        await run_web_search(settings, "q", 5)


# --- Wikipedia fallback when SearXNG has no results ------------------------


def test_parse_wikipedia_results() -> None:
    from app.services.web_search import _parse_wikipedia_results

    payload = {
        "query": {
            "search": [
                {
                    "title": "Рост человека",
                    "snippet": 'Средний <span class="searchmatch">рост</span> мужчин',
                },
                {"title": "", "snippet": "skip"},
            ]
        }
    }
    results = _parse_wikipedia_results(payload, "https://ru.wikipedia.org/w/api.php", 5)
    assert len(results) == 1
    assert results[0]["title"] == "Рост человека"
    assert results[0]["snippet"] == "Средний рост мужчин"
    assert results[0]["url"].startswith("https://ru.wikipedia.org/wiki/")
    assert "Рост_человека" in unquote(results[0]["url"])


async def test_searxng_empty_falls_back_to_wikipedia() -> None:
    requested_hosts: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.url.host)
        if request.url.host == "searxng":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {
                            "title": "Рост человека",
                            "snippet": "средний рост мужчин и женщин по странам",
                        }
                    ]
                }
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="searxng", searxng_url="http://searxng:8080")
    try:
        results = await run_web_search(settings, "средний рост по странам", 3, client=client)
    finally:
        await client.aclose()

    assert results[0]["title"] == "Рост человека"
    assert results[0]["url"].startswith("https://ru.wikipedia.org/wiki/")
    assert requested_hosts[0] == "searxng"
    assert "ru.wikipedia.org" in requested_hosts


async def test_searxng_error_falls_back_to_wikipedia() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "searxng":
            return httpx.Response(503, text="down")
        return httpx.Response(
            200,
            json={"query": {"search": [{"title": "Test", "snippet": "ok"}]}},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _settings(web_search_provider="searxng", searxng_url="http://searxng:8080")
    try:
        results = await run_web_search(settings, "test query", 3, client=client)
    finally:
        await client.aclose()

    assert results and results[0]["title"] == "Test"
