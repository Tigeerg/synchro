"""Per-user rate limit for fetch_url/research (stage 12c, H3)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.services import fetch_rate_limit
from app.services import url_fetch as url_fetch_service
from app.services import web_search as web_search_service
from app.services.fetch_rate_limit import (
    FetchRateLimitError,
    enforce_fetch_rate_limit,
    reset_fetch_rate_limiter,
    set_fetch_rate_limiter_clock,
)
from app.skills.handlers import SkillContext, SkillError
from app.skills.handlers import fetch_url as fetch_url_skill
from app.skills.handlers import research as research_skill
from tests.conftest import TEST_SECRET


def _settings(**overrides: object) -> Settings:
    base = {
        "environment": "test",
        "ai_provider": "mock",
        "jwt_secret": TEST_SECRET,
        "fetch_rate_limit_requests": 2,
        "fetch_rate_limit_window_seconds": 60,
        "web_search_provider": "searxng",
        "searxng_url": "http://searxng:8080",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def _context(user_id: uuid.UUID, settings: Settings) -> SkillContext:
    user = SimpleNamespace(id=user_id)
    return SkillContext(session=None, user=user, conversation=None, settings=settings)


@pytest.fixture(autouse=True)
def _reset_limiter():
    reset_fetch_rate_limiter()
    yield
    reset_fetch_rate_limiter()


def test_enforce_fetch_rate_limit_message_and_clock_reset() -> None:
    now = [1000.0]
    set_fetch_rate_limiter_clock(lambda: now[0])
    settings = _settings(fetch_rate_limit_requests=1, fetch_rate_limit_window_seconds=30)
    user = SimpleNamespace(id=uuid.uuid4())
    enforce_fetch_rate_limit(user, settings)
    with pytest.raises(FetchRateLimitError) as exc_info:
        enforce_fetch_rate_limit(user, settings)
    assert "слишком много запросов на загрузку страниц" in str(exc_info.value)
    assert "повторите через" in str(exc_info.value)
    assert exc_info.value.retry_after >= 1

    now[0] += 31.0
    enforce_fetch_rate_limit(user, settings)


async def test_fetch_url_skill_limit_per_user_and_reset_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [2000.0]
    set_fetch_rate_limiter_clock(lambda: now[0])
    settings = _settings(fetch_rate_limit_requests=2, fetch_rate_limit_window_seconds=60)
    calls: list[str] = []

    async def fake_fetch(url: str, *, max_chars: int = 6000, offset: int = 0, **kwargs):
        calls.append(url)
        return {
            "url": url,
            "title": "",
            "content_type": "text/plain",
            "text": "ok",
            "offset": offset,
            "truncated": False,
            "next_offset": None,
        }

    monkeypatch.setattr(url_fetch_service, "fetch_url", fake_fetch)
    first_user = _context(uuid.uuid4(), settings)
    second_user = _context(uuid.uuid4(), settings)

    await fetch_url_skill(first_user, {"url": "https://example.org/1"})
    await fetch_url_skill(first_user, {"url": "https://example.org/2"})
    with pytest.raises(SkillError, match="слишком много запросов на загрузку страниц") as err:
        await fetch_url_skill(first_user, {"url": "https://example.org/3"})
    assert err.value is not None
    assert calls == ["https://example.org/1", "https://example.org/2"]

    # Another user has an independent budget.
    await fetch_url_skill(second_user, {"url": "https://example.org/other"})
    assert calls[-1] == "https://example.org/other"

    # Advancing past the window frees a slot for the first user.
    now[0] += 61.0
    await fetch_url_skill(first_user, {"url": "https://example.org/after-window"})
    assert calls[-1] == "https://example.org/after-window"


async def test_research_skill_limit_and_no_network_on_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_fetch_rate_limiter()
    set_fetch_rate_limiter_clock(lambda: 3000.0)
    settings = _settings(fetch_rate_limit_requests=1, fetch_rate_limit_window_seconds=60)
    search_calls: list[str] = []

    async def fake_run_web_search(cfg: Settings, query: str, limit: int):
        search_calls.append(query)
        return [{"title": "T", "url": "https://example.com/page", "snippet": "s"}]

    async def fake_fetch(url: str, *, max_chars: int = 6000, offset: int = 0, **kwargs):
        return {"text": "excerpt", "truncated": False}

    monkeypatch.setattr(web_search_service, "run_web_search", fake_run_web_search)
    monkeypatch.setattr(url_fetch_service, "fetch_url", fake_fetch)
    user = _context(uuid.uuid4(), settings)

    result = await research_skill(user, {"query": "тема", "max_sources": 1})
    assert result.payload is not None
    assert search_calls == ["тема"]

    with pytest.raises(SkillError, match="слишком много запросов на загрузку страниц"):
        await research_skill(user, {"query": "тема", "max_sources": 1})
    # No search or page fetch happened for the rejected call.
    assert search_calls == ["тема"]

    other = _context(uuid.uuid4(), settings)
    await research_skill(other, {"query": "тема", "max_sources": 1})
    assert search_calls == ["тема", "тема"]
    assert fetch_rate_limit.SCOPE_FETCH == "fetch"
