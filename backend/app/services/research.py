"""Multi-query research helper: search, fetch readable excerpts, deduplicate.

Pure orchestration without database access: search and page fetching are passed
in (defaults: ``web_search.run_web_search`` wrapped by the handler and
``url_fetch.fetch_url``), so logic is fully testable without network calls.
"""

from __future__ import annotations

import asyncio
import ipaddress
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

RESEARCH_MAX_QUERIES = 4
RESEARCH_EXTRA_QUERIES = 3
RESEARCH_SEARCH_LIMIT = 8
RESEARCH_MAX_SOURCES_TOTAL = 12
RESEARCH_DEFAULT_MAX_SOURCES = 3
RESEARCH_MAX_FETCH_SOURCES = 5
RESEARCH_PER_PAGE_CHARS = 2_500
RESEARCH_TOTAL_CHARS = 12_000
RESEARCH_TIMEOUT = 30.0
RESEARCH_ERROR_MAX_CHARS = 300

SearchFn = Callable[[str, int], Awaitable[list[dict[str, Any]]]]
FetchFn = Callable[..., Awaitable[dict[str, Any]]]


class ResearchError(ValueError):
    """Research request failed (search unavailable/errored, bad arguments)."""


def normalize_url(url: str) -> str | None:
    """Normalize an http(s) URL for dedup; non-http/unsafe URLs return None."""
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    try:
        parts = urlsplit(cleaned)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not host:
        return None
    if parts.username or parts.password:
        return None
    host_lower = host.lower()
    if ":" in host_lower and not host_lower.startswith("["):
        netloc_host = f"[{host_lower}]"
    else:
        netloc_host = host_lower
    netloc = f"{netloc_host}:{port}" if port is not None else netloc_host
    path = (parts.path or "").rstrip("/")
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _is_private_host(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return True
    if not host:
        return True
    if host == "localhost" or host == "localhost.localdomain" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not address.is_global


def _clean_queries(query: str, extra_queries: Sequence[str] | None) -> list[str]:
    if not isinstance(query, str) or not query.strip():
        raise ResearchError("запрос не может быть пустым")
    candidates: list[object] = [query]
    if extra_queries is not None:
        if isinstance(extra_queries, (str, bytes)):
            raise ResearchError("queries должен быть массивом строк")
        candidates.extend(list(extra_queries))
    result: list[str] = []
    for raw in candidates:
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned or cleaned in result:
            continue
        result.append(cleaned)
        if len(result) >= RESEARCH_MAX_QUERIES:
            break
    if not result:
        raise ResearchError("запрос не может быть пустым")
    return result


def _error_text(exc: BaseException) -> str:
    text = str(exc).strip()
    if not text:
        text = exc.__class__.__name__
    return text[:RESEARCH_ERROR_MAX_CHARS]


async def run_research(
    query: str,
    queries: Sequence[str] | None = None,
    *,
    max_sources: int = RESEARCH_DEFAULT_MAX_SOURCES,
    search_fn: SearchFn,
    fetch_fn: FetchFn | None = None,
    timeout: float = RESEARCH_TIMEOUT,  # noqa: ASYNC109 - plain configurable deadline
) -> dict[str, Any]:
    """Run searches in parallel, fetch readable excerpts, return source payload."""
    used_queries = _clean_queries(query, queries)
    if fetch_fn is None:
        from app.services.url_fetch import fetch_url as fetch_fn_default

        fetch_fn = fetch_fn_default
    try:
        max_sources_int = int(max_sources)
    except (TypeError, ValueError):
        max_sources_int = RESEARCH_DEFAULT_MAX_SOURCES
    max_sources_int = max(1, min(max_sources_int, RESEARCH_MAX_FETCH_SOURCES))

    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.1, float(timeout))

    def remaining() -> float:
        return max(0.01, deadline - loop.time())

    async def search_one(search_query: str) -> list[dict[str, Any]]:
        return await asyncio.wait_for(
            search_fn(search_query, RESEARCH_SEARCH_LIMIT), timeout=remaining()
        )

    outcomes = await asyncio.gather(
        *(search_one(search_query) for search_query in used_queries),
        return_exceptions=True,
    )

    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    errors: list[BaseException] = []
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            errors.append(outcome)
            continue
        if not isinstance(outcome, list):
            continue
        for item in outcome:
            if not isinstance(item, dict):
                continue
            normalized = normalize_url(str(item.get("url") or ""))
            if normalized is None or normalized in seen:
                continue
            seen.add(normalized)
            title = str(item.get("title") or normalized).strip() or normalized
            snippet = str(item.get("snippet") or "").strip()
            sources.append(
                {
                    "title": title,
                    "url": normalized,
                    "snippet": snippet,
                    "fetched": False,
                    "excerpt": None,
                    "truncated": False,
                    "error": None,
                }
            )
            if len(sources) >= RESEARCH_MAX_SOURCES_TOTAL:
                break
        if len(sources) >= RESEARCH_MAX_SOURCES_TOTAL:
            break

    if errors and len(errors) == len(used_queries):
        raise ResearchError(f"не удалось выполнить веб-поиск: {_error_text(errors[0])}")

    to_fetch = sources[:max_sources_int]

    async def fetch_one(
        source: dict[str, Any],
    ) -> tuple[bool, str | None, bool, str | None]:
        if _is_private_host(source["url"]):
            return False, None, False, "url points to a private address"
        try:
            result = await asyncio.wait_for(
                fetch_fn(  # type: ignore[misc]
                    source["url"],
                    max_chars=RESEARCH_PER_PAGE_CHARS,
                    offset=0,
                ),
                timeout=remaining(),
            )
        except Exception as exc:  # noqa: BLE001 - one failed page must not break research
            return False, None, False, _error_text(exc)
        if not isinstance(result, dict):
            return False, None, False, "некорректный ответ загрузки страницы"
        raw_text = result.get("text")
        text = raw_text if isinstance(raw_text, str) else ""
        truncated = bool(result.get("truncated"))
        if len(text) > RESEARCH_PER_PAGE_CHARS:
            text = text[:RESEARCH_PER_PAGE_CHARS]
            truncated = True
        return True, text, truncated, None

    fetched = await asyncio.gather(*(fetch_one(source) for source in to_fetch))
    total_chars = 0
    pages_fetched = 0
    for source, (ok, text, truncated, error) in zip(to_fetch, fetched, strict=True):
        if not ok:
            source["error"] = error or "ошибка загрузки страницы"
            continue
        pages_fetched += 1
        remaining_total = max(0, RESEARCH_TOTAL_CHARS - total_chars)
        page_text = text or ""
        excerpt = page_text[:remaining_total]
        if len(excerpt) < len(page_text):
            truncated = True
        source["fetched"] = True
        source["excerpt"] = excerpt
        source["truncated"] = truncated
        source["error"] = None
        total_chars += len(excerpt)

    return {
        "queries": used_queries,
        "sources": sources,
        "pages_fetched": pages_fetched,
        "total_chars": total_chars,
    }
