from __future__ import annotations

import asyncio
import base64
import html
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx

from app.core.config import Settings
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

# Bounds on a single web search call to the model tool.
MAX_RESULTS = 10
# Firecrawl returns query-relevant highlights (often 1-2k chars); keep enough
# context per hit so one search is actually useful instead of a one-line teaser.
_MAX_SNIPPET_CHARS = 1500
# Yandex Search API v2 can briefly answer 429/5xx; retry once before failing.
_SEARCH_RETRY_DELAY_SECONDS = 1.0
_SEARCH_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

# Fallback when SearXNG returns zero results (its upstream engines are often
# rate-limited/CAPTCHA from a datacenter IP). Wikipedia's search API needs no
# key and is reliable; fetch_url then reads the selected pages.
_WIKI_LANGS = (
    ("ru", "https://ru.wikipedia.org/w/api.php"),
    ("en", "https://en.wikipedia.org/w/api.php"),
)
_WIKI_HEADERS = {
    "User-Agent": "SynchroSearch/1.0 (https://synchroai.ru; help@synchroai.ru) httpx",
    "Accept": "application/json",
}
_WIKI_TIMEOUT_SECONDS = 8.0
_SEARCH_STOPWORDS_RE = re.compile(
    r"(?iu)\b(?:можешь|можете|найди|найти|поищи|покажи|расскажи|информацию|информация|"
    r"данные|построй|построить|сделай|создай|красивый|красивое|график|графики|"
    r"сравнения|сравнить|пожалуйста|нужно|надо|про|для|как|какие|какой|какая|что|"
    r"где|когда|разных|разные|о|об|в|во|на|по|и|а|но|с|со|из|от|до|"
    r"the|please|can|you|find|information|about|and|build|make|chart|graph|"
    r"compare|by|of|in|for)\b"
)


def _simplify_search_query(query: str) -> str:
    """Strip question/filler words so MediaWiki ranks the key terms first."""
    cleaned = _SEARCH_STOPWORDS_RE.sub(" ", query.replace("?", " "))
    cleaned = cleaned.replace("«", " ").replace("»", " ").replace('"', " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-")
    return cleaned or query.strip()


def _strip_html(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _parse_wikipedia_results(payload: object, api_url: str, limit: int) -> list[dict]:
    """Map a MediaWiki ``list=search`` response into unified result dicts."""
    if not isinstance(payload, dict):
        return []
    query = payload.get("query")
    if not isinstance(query, dict):
        return []
    raw_items = query.get("search")
    if not isinstance(raw_items, list):
        return []
    base = api_url.split("/w/api.php")[0]
    results: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        url = f"{base}/wiki/{quote(title.replace(' ', '_'))}"
        snippet = _strip_html(str(item.get("snippet") or ""))
        results.append({"title": title, "url": url, "snippet": snippet[:_MAX_SNIPPET_CHARS]})
        if len(results) >= limit:
            break
    return results


async def _search_wikipedia(query: str, limit: int, client: httpx.AsyncClient) -> list[dict]:
    has_cyrillic = bool(re.search(r"[а-яёА-ЯЁ]", query))
    langs = _WIKI_LANGS if has_cyrillic else tuple(reversed(_WIKI_LANGS))
    simplified = _simplify_search_query(query)
    queries = [simplified]
    if simplified != query.strip() and query.strip():
        queries.append(query.strip())
    seen: set[str] = set()
    results: list[dict] = []
    for _lang, api_url in langs:
        for candidate in queries:
            try:
                response = await client.get(
                    api_url,
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": candidate,
                        "format": "json",
                        "srlimit": max(1, min(limit, 10)),
                        "utf8": 1,
                    },
                    headers=_WIKI_HEADERS,
                    timeout=_WIKI_TIMEOUT_SECONDS,
                )
            except httpx.HTTPError:
                continue
            if response.status_code != 200:
                continue
            try:
                payload = response.json()
            except ValueError:
                continue
            for item in _parse_wikipedia_results(payload, api_url, limit):
                if item["url"] in seen:
                    continue
                seen.add(item["url"])
                results.append(item)
                if len(results) >= limit:
                    return results
            if results:
                # The first language/query that produced hits is enough; avoid
                # spending time on a second wiki for every query.
                return results
    return results


class WebSearchError(ServiceError):
    """Web search failed or is not configured; surfaced to the model as an error."""

    status_code = 503
    code = "web_search_unavailable"


def _decode_yandex_results(raw_b64: str, limit: int) -> list[dict]:
    """Decode Yandex Search API's base64 XML payload into result dicts."""
    if not raw_b64:
        return []
    try:
        xml_bytes = base64.b64decode(raw_b64)
        root = ET.fromstring(xml_bytes)
    except (ValueError, ET.ParseError):
        return []

    results: list[dict] = []
    for doc in root.iter("doc"):
        url = (doc.findtext("url") or "").strip()
        if not url:
            continue
        title_el = doc.find("title")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""
        snippet = ""
        passages = doc.find("passages")
        if passages is not None:
            parts = ["".join(p.itertext()).strip() for p in passages.iter("passage")]
            snippet = " ".join(part for part in parts if part)
        results.append({"title": title or url, "url": url, "snippet": snippet[:_MAX_SNIPPET_CHARS]})
        if len(results) >= limit:
            break
    return results


def _parse_firecrawl_results(payload: object, limit: int) -> list[dict]:
    """Map Firecrawl v2 search JSON into unified {title, url, snippet} dicts."""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if isinstance(data, dict):
        raw_items = data.get("web")
    elif isinstance(data, list):
        raw_items = data
    else:
        raw_items = None
    if not isinstance(raw_items, list):
        return []
    results: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        title = str(item.get("title") or url).strip()
        snippet = str(item.get("description") or item.get("snippet") or "").strip()
        results.append({"title": title, "url": url, "snippet": snippet[:_MAX_SNIPPET_CHARS]})
        if len(results) >= limit:
            break
    return results


async def _search_firecrawl(
    settings: Settings, query: str, limit: int, client: httpx.AsyncClient
) -> list[dict]:
    headers = {"Content-Type": "application/json"}
    api_key = ""
    if settings.firecrawl_api_key is not None:
        api_key = settings.firecrawl_api_key.get_secret_value().strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    body = {"query": query, "limit": limit, "sources": ["web"]}
    last_error: WebSearchError | None = None
    last_cause: Exception | None = None
    for attempt in range(2):
        try:
            response = await client.post(
                settings.firecrawl_search_endpoint, json=body, headers=headers
            )
        except httpx.HTTPError as exc:
            last_error = WebSearchError("web search request failed")
            last_cause = exc
        else:
            last_cause = None
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise WebSearchError("web search returned invalid JSON") from exc
                if isinstance(payload, dict) and payload.get("success") is False:
                    raise WebSearchError("web search returned an error")
                return _parse_firecrawl_results(payload, limit)
            if response.status_code == 429:
                last_error = WebSearchError(
                    "web search is temporarily unavailable (provider rate limit); "
                    "use the results already collected"
                )
            else:
                last_error = WebSearchError(f"web search failed with HTTP {response.status_code}")
            if response.status_code not in _SEARCH_RETRYABLE_STATUSES:
                raise last_error
        if attempt == 0:
            await asyncio.sleep(_SEARCH_RETRY_DELAY_SECONDS)
    if last_error is None:  # pragma: no cover - loop always sets an error on failure
        raise WebSearchError("web search request failed")
    if last_cause is not None:
        raise last_error from last_cause
    raise last_error


def _parse_searxng_results(payload: object, limit: int) -> list[dict]:
    """Map a SearXNG JSON response into unified {title, url, snippet} dicts."""
    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("results")
    if not isinstance(raw_items, list):
        return []
    results: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        title = str(item.get("title") or url).strip()
        snippet = str(item.get("content") or "").strip()
        results.append({"title": title, "url": url, "snippet": snippet[:_MAX_SNIPPET_CHARS]})
        if len(results) >= limit:
            break
    return results


async def _search_searxng(
    settings: Settings, query: str, limit: int, client: httpx.AsyncClient
) -> list[dict]:
    base = settings.searxng_url.strip().rstrip("/")
    params: dict[str, object] = {
        "q": query,
        "format": "json",
        "language": "auto",
        "safesearch": 1,
    }
    engines = settings.searxng_engines.strip()
    if engines:
        params["engines"] = engines
    try:
        response = await client.get(f"{base}/search", params=params)
    except httpx.HTTPError as exc:
        raise WebSearchError("web search request failed") from exc
    if response.status_code != 200:
        raise WebSearchError(f"web search failed with HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise WebSearchError("web search returned invalid JSON") from exc
    results = _parse_searxng_results(payload, limit)
    if not results and isinstance(payload, dict):
        unresponsive = payload.get("unresponsive_engines")
        if isinstance(unresponsive, list) and unresponsive:
            # SearXNG answered 200 but every engine failed (timeouts, rate
            # limits). Surface an error after the Wikipedia fallback instead
            # of pretending the search simply found nothing.
            raise WebSearchError("web search engines are temporarily unavailable")
    return results


async def _search_yandex(
    settings: Settings, query: str, limit: int, client: httpx.AsyncClient
) -> list[dict]:
    key, folder = settings.yandex_search_credentials
    if not (key and folder):
        raise WebSearchError("yandex search is not configured")
    body = {
        "query": {
            "searchType": "SEARCH_TYPE_RU",
            "queryText": query,
            "familyMode": "FAMILY_MODE_MODERATE",
        },
        "folderId": folder,
        "responseFormat": "FORMAT_XML",
    }
    headers = {"Authorization": f"Api-Key {key}"}
    last_error: WebSearchError | None = None
    last_cause: Exception | None = None
    for attempt in range(2):
        try:
            response = await client.post(
                settings.yandex_search_endpoint, json=body, headers=headers
            )
        except httpx.HTTPError as exc:
            last_error = WebSearchError("web search request failed")
            last_cause: Exception | None = exc
        else:
            last_cause = None
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise WebSearchError("web search returned invalid JSON") from exc
                raw = payload.get("rawData") if isinstance(payload, dict) else None
                return _decode_yandex_results(raw or "", limit)
            last_error = WebSearchError(f"web search failed with HTTP {response.status_code}")
            if response.status_code not in _SEARCH_RETRYABLE_STATUSES:
                raise last_error
        if attempt == 0:
            await asyncio.sleep(_SEARCH_RETRY_DELAY_SECONDS)
    if last_error is None:  # pragma: no cover - loop always sets an error on failure
        raise WebSearchError("web search request failed")
    if last_cause is not None:
        raise last_error from last_cause
    raise last_error


async def _fetch_page_excerpt(url: str, max_chars: int, timeout_seconds: float) -> str:
    """Best-effort readable excerpt of a search result page (SSRF-safe fetch)."""
    if not url.strip():
        return ""
    from app.services.url_fetch import fetch_url

    try:
        page = await asyncio.wait_for(
            fetch_url(url, max_chars=max_chars),
            timeout=max(1.0, timeout_seconds),
        )
    except Exception:  # noqa: BLE001 - enrichment must never fail the search
        return ""
    text = " ".join(str(page.get("text") or "").split())
    return text[:max_chars]


async def _enrich_results(results: list[dict], settings: Settings) -> list[dict]:
    """Append page excerpts to the top SearXNG/fallback results.

    SearXNG returns short snippets (~150 chars); fetching the top pages gives
    the model the depth of OpenCode's full-content websearch without paid keys.
    """
    pages = max(0, min(int(settings.web_search_enrich_pages), len(results)))
    if pages == 0:
        return results
    excerpts = await asyncio.gather(
        *(
            _fetch_page_excerpt(
                str(results[index].get("url") or ""),
                settings.web_search_enrich_chars,
                settings.web_search_enrich_timeout_seconds,
            )
            for index in range(pages)
        )
    )
    enriched: list[dict] = []
    for index, item in enumerate(results):
        excerpt = excerpts[index] if index < len(excerpts) else ""
        if not excerpt:
            enriched.append(item)
            continue
        base = str(item.get("snippet") or "").strip()
        page_block = "Фрагмент страницы:\n" + excerpt
        snippet = f"{base}\n\n{page_block}" if base else page_block
        enriched.append({**item, "snippet": snippet})
    return enriched


async def _searxng_then_wikipedia(
    settings: Settings,
    query: str,
    bounded: int,
    client: httpx.AsyncClient,
) -> tuple[list[dict], WebSearchError | None]:
    """Fallback chain: self-hosted SearXNG, then Wikipedia.

    Returns ``(results, error)``: ``error`` is set only when every attempted
    provider failed (an empty result from a healthy provider returns no error).
    """
    fallback_error: WebSearchError | None = None
    if settings.searxng_url.strip():
        for attempt in range(2):
            try:
                results = await _search_searxng(settings, query, bounded, client)
            except WebSearchError as exc:
                fallback_error = exc
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue
            else:
                if results:
                    return results, None
                wiki = await _search_wikipedia(query, bounded, client)
                return wiki, None
            break
    else:
        wiki = await _search_wikipedia(query, bounded, client)
        if wiki:
            return wiki, None
        return [], WebSearchError("searxng fallback is not configured")
    wiki = await _search_wikipedia(query, bounded, client)
    if wiki:
        return wiki, None
    return [], fallback_error


async def run_web_search_for_user(
    settings: Settings,
    query: str,
    limit: int,
    *,
    user_id: str | None = None,
) -> list[dict]:
    """Server search first; if it fails/returns nothing, ask the user's client.

    The client bridge (browser/desktop) searches from the user's IP via keyless
    Parallel/Exa MCP and posts results back. When no client is connected the
    helper does not wait and preserves the original server error/empty result.
    """
    server_error: WebSearchError | None = None
    try:
        results = await run_web_search(settings, query, limit)
    except WebSearchError as exc:
        results = []
        server_error = exc
    if results:
        return results
    if settings.client_search_enabled and user_id:
        from app.services.client_search import client_search_service

        client_results = await client_search_service.request(
            user_id,
            query,
            limit,
            settings.client_search_timeout_seconds,
        )
        if client_results:
            logger.info(
                "client_search_fallback query=%r results=%s",
                query[:80],
                len(client_results),
            )
            return client_results
    if server_error is not None:
        raise server_error
    return results


async def run_web_search(
    settings: Settings,
    query: str,
    limit: int,
    client: httpx.AsyncClient | None = None,
) -> list[dict]:
    """Search the web with the configured provider; return [{title, url, snippet}].

    Firecrawl's free plan caps ``/search`` at 10 requests/minute per team, while
    an agent turn can legitimately burst dozens of queries. On a Firecrawl
    failure or empty answer we transparently fall back to the self-hosted
    SearXNG instance (then Wikipedia) instead of failing the call or burning a
    "search limit" error into the answer.
    """
    if not settings.web_search_ready:
        raise WebSearchError("web search is not configured")

    bounded = max(1, min(limit, MAX_RESULTS, settings.web_search_max_results))
    own_client = client is None
    if own_client:
        # Bind to 0.0.0.0 to force IPv4: the host has no working IPv6 route and
        # dual-stack hosts (e.g. ru.wikipedia.org) otherwise time out.
        client = httpx.AsyncClient(
            timeout=settings.web_search_timeout_seconds,
            headers={"User-Agent": "Synchro/1.0 (+https://synchroai.ru)"},
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )
    try:
        if settings.web_search_provider == "firecrawl":
            try:
                results = await _search_firecrawl(settings, query, bounded, client)  # type: ignore[arg-type]
            except WebSearchError as primary_error:
                fallback, fallback_error = await _searxng_then_wikipedia(
                    settings,
                    query,
                    bounded,
                    client,  # type: ignore[arg-type]
                )
                if fallback:
                    logger.info(
                        "web_search_fallback primary=firecrawl results=%s reason=%s",
                        len(fallback),
                        primary_error,
                    )
                    return await _enrich_results(fallback, settings)
                if fallback_error is None:
                    return []
                raise primary_error from fallback_error
            if results:
                return results
            fallback, _ = await _searxng_then_wikipedia(
                settings,
                query,
                bounded,
                client,  # type: ignore[arg-type]
            )
            if fallback:
                logger.info("web_search_fallback primary=firecrawl empty results=%s", len(fallback))
                return await _enrich_results(fallback, settings)
            return fallback
        if settings.web_search_provider == "searxng":
            results, search_error = await _searxng_then_wikipedia(
                settings,
                query,
                bounded,
                client,  # type: ignore[arg-type]
            )
            if results:
                return await _enrich_results(results, settings)
            if search_error is not None:
                raise search_error
            return []
        return await _search_yandex(settings, query, bounded, client)  # type: ignore[arg-type]
    finally:
        if own_client and client is not None:
            await client.aclose()
