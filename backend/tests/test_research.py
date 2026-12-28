"""Research skill: multi-query search, URL normalization, excerpts and limits."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from app.core.config import Settings
from app.models.chat import Conversation
from app.services import url_fetch as url_fetch_service
from app.services import web_search as web_search_service
from app.services.chat import _resolve_skills
from app.services.research import (
    RESEARCH_MAX_SOURCES_TOTAL,
    RESEARCH_PER_PAGE_CHARS,
    RESEARCH_TOTAL_CHARS,
    ResearchError,
    normalize_url,
    run_research,
)
from app.skills.handlers import SkillContext, SkillError
from app.skills.handlers import research as research_skill
from app.skills.registry import get_skill
from tests.conftest import TEST_SECRET


def _settings(**overrides: object) -> Settings:
    base = {
        "environment": "test",
        "jwt_secret": TEST_SECRET,
        "web_search_provider": "searxng",
        "searxng_url": "http://searxng:8080",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_normalize_url_lowercases_host_and_strips_fragment_and_slash() -> None:
    assert normalize_url("HTTPS://Example.COM/Path/?q=1#section") == "https://example.com/Path?q=1"
    assert normalize_url("http://Example.com/") == "http://example.com"
    assert normalize_url("http://Example.com:8080/a/b/") == "http://example.com:8080/a/b"
    assert normalize_url("ftp://example.com/file") is None
    assert normalize_url("file:///etc/passwd") is None
    assert normalize_url("mailto:user@example.com") is None
    assert normalize_url("http://user:pass@example.com/") is None
    assert normalize_url("http://") is None
    assert normalize_url("") is None
    assert normalize_url("http://[::1]/") == "http://[::1]"


async def test_research_multiple_queries_dedup_limits_and_order() -> None:
    calls: list[tuple[str, int]] = []

    async def fake_search(query: str, limit: int) -> list[dict]:
        calls.append((query, limit))
        if query == "основной":
            return [
                {"title": "A", "url": "HTTPS://Example.COM/a/#frag", "snippet": "sa"},
                {"title": "A dup", "url": "https://example.com/a", "snippet": "dup"},
                {"title": "Non-http", "url": "ftp://example.com/x", "snippet": "no"},
                {"title": "B", "url": "https://example.com/b", "snippet": "sb"},
            ]
        if query == "доп1":
            return [{"title": "B dup", "url": "https://example.com/b/", "snippet": "db"}]
        if query == "доп2":
            return [{"title": "C", "url": "https://other.example/c", "snippet": "sc"}]
        return []

    fetched_urls: list[str] = []

    async def fake_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        fetched_urls.append(url)
        assert max_chars == RESEARCH_PER_PAGE_CHARS
        assert offset == 0
        return {"text": f"text {url}", "truncated": False}

    result = await run_research(
        "основной",
        ["доп1", "доп2", "доп3", "доп4", "доп5"],  # capped to 4 total queries
        max_sources=2,
        search_fn=fake_search,
        fetch_fn=fake_fetch,
    )
    assert result["queries"] == ["основной", "доп1", "доп2", "доп3"]
    assert calls == [("основной", 8), ("доп1", 8), ("доп2", 8), ("доп3", 8)]
    assert [source["url"] for source in result["sources"]] == [
        "https://example.com/a",
        "https://example.com/b",
        "https://other.example/c",
    ]
    assert fetched_urls == ["https://example.com/a", "https://example.com/b"]
    assert result["sources"][0]["title"] == "A"
    assert result["sources"][0]["fetched"] is True
    assert result["sources"][0]["excerpt"] == "text https://example.com/a"
    assert result["sources"][2]["fetched"] is False
    assert result["sources"][2]["excerpt"] is None
    assert result["sources"][2]["error"] is None
    assert result["pages_fetched"] == 2
    assert result["total_chars"] == len("text https://example.com/a") + len(
        "text https://example.com/b"
    )


async def test_research_caps_total_sources_and_max_sources() -> None:
    async def fake_search(query: str, limit: int) -> list[dict]:
        return [
            {"title": f"T{i}", "url": f"https://example.com/{i}", "snippet": ""} for i in range(20)
        ]

    fetched: list[str] = []

    async def fake_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        fetched.append(url)
        return {"text": "x", "truncated": False}

    result = await run_research("q", max_sources=10, search_fn=fake_search, fetch_fn=fake_fetch)
    assert len(result["sources"]) == RESEARCH_MAX_SOURCES_TOTAL
    # max_sources is capped at 5.
    assert len(fetched) == 5


async def test_research_page_failures_do_not_fail_and_private_urls_not_fetched() -> None:
    fetched: list[str] = []

    async def fake_search(query: str, limit: int) -> list[dict]:
        return [
            {"title": "Private", "url": "http://127.0.0.1/secret", "snippet": ""},
            {"title": "Local", "url": "http://localhost:8000/", "snippet": ""},
            {"title": "Broken", "url": "https://example.com/broken", "snippet": ""},
            {"title": "Good", "url": "https://example.com/good", "snippet": "s"},
        ]

    async def fake_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        fetched.append(url)
        if "broken" in url:
            raise RuntimeError("remote server returned HTTP 500")
        return {"text": "д" * 5000, "truncated": False}

    result = await run_research("q", max_sources=4, search_fn=fake_search, fetch_fn=fake_fetch)
    assert fetched == ["https://example.com/broken", "https://example.com/good"]
    private, local, broken, good = result["sources"]
    assert private["fetched"] is False and private["excerpt"] is None
    assert private["error"] and "private" in private["error"]
    assert local["fetched"] is False and local["error"]
    assert broken["fetched"] is False and broken["excerpt"] is None
    assert "HTTP 500" in (broken["error"] or "")
    assert good["fetched"] is True
    assert len(good["excerpt"] or "") == RESEARCH_PER_PAGE_CHARS
    assert good["truncated"] is True
    assert result["pages_fetched"] == 1
    assert result["total_chars"] == RESEARCH_PER_PAGE_CHARS


async def test_research_total_chars_budget_and_timeout() -> None:
    async def fake_search(query: str, limit: int) -> list[dict]:
        return [
            {"title": f"T{i}", "url": f"https://example.com/{i}", "snippet": ""} for i in range(5)
        ]

    async def big_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        return {"text": "a" * max_chars, "truncated": False}

    result = await run_research("q", max_sources=5, search_fn=fake_search, fetch_fn=big_fetch)
    assert result["pages_fetched"] == 5
    assert result["total_chars"] == RESEARCH_TOTAL_CHARS
    lengths = [len(source["excerpt"] or "") for source in result["sources"]]
    assert lengths == [2500, 2500, 2500, 2500, 2000]
    assert result["sources"][-1]["truncated"] is True

    async def slow_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        await asyncio.sleep(1)
        return {"text": "late", "truncated": False}

    timed = await run_research(
        "q", max_sources=1, search_fn=fake_search, fetch_fn=slow_fetch, timeout=0.05
    )
    assert timed["sources"][0]["fetched"] is False
    assert timed["sources"][0]["excerpt"] is None
    assert timed["sources"][0]["error"]
    assert timed["pages_fetched"] == 0


async def test_research_search_errors_and_empty_results() -> None:
    async def empty_search(query: str, limit: int) -> list[dict]:
        return []

    empty = await run_research("q", search_fn=empty_search, fetch_fn=None)
    assert empty == {"queries": ["q"], "sources": [], "pages_fetched": 0, "total_chars": 0}

    async def broken_search(query: str, limit: int) -> list[dict]:
        raise RuntimeError("search down")

    with pytest.raises(ResearchError, match="search down"):
        await run_research("q", search_fn=broken_search)

    async def mixed_search(query: str, limit: int) -> list[dict]:
        if query == "bad":
            raise RuntimeError("bad query")
        return [{"title": "Ok", "url": "https://example.com/ok", "snippet": ""}]

    async def ok_fetch(url: str, *, max_chars: int, offset: int) -> dict:
        return {"text": "ok", "truncated": False}

    mixed = await run_research(
        "bad",
        ["good"],
        search_fn=mixed_search,
        fetch_fn=ok_fetch,
    )
    assert len(mixed["sources"]) == 1
    assert mixed["sources"][0]["url"] == "https://example.com/ok"
    with pytest.raises(ResearchError):
        await run_research("   ", search_fn=mixed_search)


async def test_research_skill_payload_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    search_calls: list[tuple[str, int]] = []

    async def fake_run_web_search(settings, query: str, limit: int):
        search_calls.append((query, limit))
        return [
            {"title": "First", "url": "https://example.com/1", "snippet": "one"},
            {"title": "Second", "url": "https://example.com/2", "snippet": "two"},
        ]

    async def fake_fetch(url: str, *, max_chars: int = 6000, offset: int = 0, **kwargs):
        return {"text": f"excerpt for {url}", "truncated": False}

    monkeypatch.setattr(web_search_service, "run_web_search", fake_run_web_search)
    monkeypatch.setattr(url_fetch_service, "fetch_url", fake_fetch)
    context = SkillContext(
        session=None,
        user=None,
        conversation=None,
        settings=_settings(),
    )
    result = await research_skill(
        context,
        {"query": "тема", "queries": ["уточнение"], "max_sources": 1},
    )
    assert search_calls == [("тема", 8), ("уточнение", 8)]
    assert result.summary == "источников 2, страниц 1"
    payload = result.payload
    assert payload is not None
    assert payload["queries"] == ["тема", "уточнение"]
    assert payload["pages_fetched"] == 1
    assert payload["total_chars"] == len("excerpt for https://example.com/1")
    source = payload["sources"][0]
    assert source == {
        "title": "First",
        "url": "https://example.com/1",
        "snippet": "one",
        "fetched": True,
        "excerpt": "excerpt for https://example.com/1",
        "truncated": False,
        "error": None,
    }
    assert payload["sources"][1]["fetched"] is False

    none_context = SkillContext(
        session=None,
        user=None,
        conversation=None,
        settings=_settings(web_search_provider="none"),
    )
    with pytest.raises(SkillError, match="веб-поиск не настроен"):
        await research_skill(none_context, {"query": "тема"})

    clamped = await research_skill(context, {"query": "тема", "queries": ["a", "b", "c", "d"]})
    assert clamped.payload is not None
    assert clamped.payload["queries"][:1] == ["тема"]
    assert len(clamped.payload["queries"]) == 4  # query + first three extras
    with pytest.raises(SkillError):
        await research_skill(context, {"query": "тема", "queries": "not-array"})
    with pytest.raises(SkillError):
        await research_skill(context, {"query": "тема", "max_sources": 6})
    with pytest.raises(SkillError):
        await research_skill(context, {"query": "x" * 401})


def test_research_offered_only_when_web_search_ready() -> None:
    conversation = Conversation(user_id=uuid.uuid4(), title="Chat", model="test-model")
    ready = _resolve_skills(conversation, _settings())
    ready_keys = {skill.key for skill in ready}
    assert {"web_search", "research"} <= ready_keys
    not_ready = _resolve_skills(conversation, _settings(web_search_provider="none"))
    not_ready_keys = {skill.key for skill in not_ready}
    assert "web_search" not in not_ready_keys
    assert "research" not in not_ready_keys


def test_research_catalog_entry_and_schema() -> None:
    skill = get_skill("research")
    assert skill is not None
    assert skill.danger == "safe"
    assert skill.tier == "base"
    assert skill.trust == "platform"
    assert skill.version == "1.0.0"
    assert skill.review_status == "reviewed"
    properties = skill.input_schema["properties"]
    assert properties["query"]["minLength"] == 1
    assert properties["query"]["maxLength"] == 400
    assert properties["queries"]["maxItems"] == 3
    assert properties["max_sources"]["minimum"] == 1
    assert properties["max_sources"]["maximum"] == 5
    assert properties["max_sources"]["default"] == 3
    assert skill.input_schema["required"] == ["query"]
    assert "источник" in skill.description
    assert "web_search" in skill.description
