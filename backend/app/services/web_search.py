from __future__ import annotations

import base64
import xml.etree.ElementTree as ET

import httpx

from app.core.config import Settings
from app.services.errors import ServiceError

# Bounds on a single web search call to the model tool.
MAX_RESULTS = 10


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
        results.append({"title": title or url, "url": url, "snippet": snippet[:500]})
        if len(results) >= limit:
            break
    return results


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
        results.append({"title": title, "url": url, "snippet": snippet[:500]})
        if len(results) >= limit:
            break
    return results


async def _search_searxng(
    settings: Settings, query: str, limit: int, client: httpx.AsyncClient
) -> list[dict]:
    base = settings.searxng_url.strip().rstrip("/")
    try:
        response = await client.get(
            f"{base}/search",
            params={"q": query, "format": "json", "language": "ru", "safesearch": 1},
        )
    except httpx.HTTPError as exc:
        raise WebSearchError("web search request failed") from exc
    if response.status_code != 200:
        raise WebSearchError(f"web search failed with HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise WebSearchError("web search returned invalid JSON") from exc
    return _parse_searxng_results(payload, limit)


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
    try:
        response = await client.post(settings.yandex_search_endpoint, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise WebSearchError("web search request failed") from exc
    if response.status_code != 200:
        raise WebSearchError(f"web search failed with HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise WebSearchError("web search returned invalid JSON") from exc
    raw = payload.get("rawData") if isinstance(payload, dict) else None
    return _decode_yandex_results(raw or "", limit)


async def run_web_search(
    settings: Settings,
    query: str,
    limit: int,
    client: httpx.AsyncClient | None = None,
) -> list[dict]:
    """Search the web with the configured provider; return [{title, url, snippet}]."""
    if not settings.web_search_ready:
        raise WebSearchError("web search is not configured")

    bounded = max(1, min(limit, MAX_RESULTS, settings.web_search_max_results))
    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            timeout=settings.web_search_timeout_seconds,
            headers={"User-Agent": "Synchro/1.0 (+https://synchroai.ru)"},
        )
    try:
        if settings.web_search_provider == "searxng":
            return await _search_searxng(settings, query, bounded, client)  # type: ignore[arg-type]
        return await _search_yandex(settings, query, bounded, client)  # type: ignore[arg-type]
    finally:
        if own_client and client is not None:
            await client.aclose()
