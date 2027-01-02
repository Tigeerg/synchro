"""Client-side web search bridge (browser/desktop fallback).

The server cannot reach keyless Parallel/Exa MCP endpoints (Cloudflare blocks
datacenter IPs), but a logged-in user's browser or desktop client can. When the
server-side search chain has failed, ``run_web_search_for_user`` queues a small
task for the user; a connected client claims it, searches from the user's IP
and posts normalized results back. If no client is listening, the request
returns ``None`` immediately so the normal error/fallback path is unchanged.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# A claim long-poll refreshes the "client is here" timestamp; between polls we
# still consider the client connected during this window.
CLIENT_ACTIVE_WINDOW_SECONDS = 5.0
MAX_PENDING_PER_USER = 8
MAX_CLIENT_RESULTS = 10
MAX_TITLE_CHARS = 300
MAX_URL_CHARS = 2000
MAX_SNIPPET_CHARS = 1500
CLAIM_POLL_STEP_SECONDS = 0.1


@dataclass
class _PendingSearch:
    id: str
    user_id: str
    query: str
    limit: int
    future: asyncio.Future[list[dict[str, Any]] | None]


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _valid_http_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme.lower() in {"http", "https"} and bool(parts.hostname)


def sanitize_client_results(items: object) -> list[dict[str, str]]:
    """Bound and validate untrusted client-provided search results."""
    if not isinstance(items, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = _clean_text(item.get("url"), MAX_URL_CHARS)
        if not url or not _valid_http_url(url):
            continue
        title = _clean_text(item.get("title"), MAX_TITLE_CHARS) or url
        snippet = _clean_text(item.get("snippet"), MAX_SNIPPET_CHARS)
        cleaned.append({"title": title, "url": url, "snippet": snippet})
        if len(cleaned) >= MAX_CLIENT_RESULTS:
            break
    return cleaned


class ClientSearchService:
    """In-memory user-scoped queue of search tasks for connected clients."""

    def __init__(self) -> None:
        self._pending: dict[str, list[_PendingSearch]] = {}
        # Requests survive the transition from "queued" to "claimed" so the
        # result endpoint can still resolve the waiting future by request id.
        self._inflight: dict[str, _PendingSearch] = {}
        self._seen: dict[str, float] = {}

    def reset(self) -> None:
        for request in self._inflight.values():
            if not request.future.done():
                request.future.cancel()
        self._pending.clear()
        self._inflight.clear()
        self._seen.clear()

    def mark_seen(self, user_id: str) -> None:
        self._seen[user_id] = time.monotonic()

    def has_active_client(self, user_id: str) -> bool:
        last = self._seen.get(user_id)
        return last is not None and time.monotonic() - last <= CLIENT_ACTIVE_WINDOW_SECONDS

    def pending_count(self, user_id: str) -> int:
        return len(self._pending.get(user_id, []))

    async def request(
        self,
        user_id: str,
        query: str,
        limit: int,
        timeout_seconds: float,
    ) -> list[dict[str, str]] | None:
        """Ask a connected client to search; return None if none/too late."""
        if not user_id or not query.strip():
            return None
        if not self.has_active_client(user_id):
            return None
        bounded_limit = max(1, min(int(limit), MAX_CLIENT_RESULTS))
        queue = self._pending.setdefault(user_id, [])
        if len(queue) >= MAX_PENDING_PER_USER:
            return None
        loop = asyncio.get_running_loop()
        pending = _PendingSearch(
            id=uuid.uuid4().hex,
            user_id=user_id,
            query=query.strip()[:400],
            limit=bounded_limit,
            future=loop.create_future(),
        )
        queue.append(pending)
        self._inflight[pending.id] = pending
        try:
            result = await asyncio.wait_for(
                asyncio.shield(pending.future),
                timeout=max(0.1, float(timeout_seconds)),
            )
            return result
        except TimeoutError:
            logger.info("client_search_timeout user=%s id=%s", user_id, pending.id)
            return None
        finally:
            if not pending.future.done():
                pending.future.cancel()
            current = self._pending.get(user_id)
            if current and pending in current:
                current.remove(pending)
            if current is not None and not current:
                self._pending.pop(user_id, None)
            self._inflight.pop(pending.id, None)

    async def claim(self, user_id: str, wait_seconds: float) -> dict[str, Any] | None:
        """Long-poll for one pending search task of this user."""
        deadline = time.monotonic() + max(0.0, min(float(wait_seconds), 3.0))
        while True:
            self.mark_seen(user_id)
            queue = self._pending.get(user_id)
            if queue:
                request = queue.pop(0)
                if not queue:
                    self._pending.pop(user_id, None)
                return {"id": request.id, "query": request.query, "limit": request.limit}
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            await asyncio.sleep(min(CLAIM_POLL_STEP_SECONDS, remaining))

    def submit(
        self,
        user_id: str,
        request_id: str,
        results: object,
        error: str | None = None,
    ) -> bool:
        request = self._inflight.get(request_id)
        if request is None or request.user_id != user_id:
            return False
        self._inflight.pop(request_id, None)
        queue = self._pending.get(user_id)
        if queue and request in queue:
            queue.remove(request)
            if not queue:
                self._pending.pop(user_id, None)
        if not request.future.done():
            cleaned = sanitize_client_results(results)
            if not cleaned and error:
                logger.info(
                    "client_search_error user=%s id=%s error=%s",
                    user_id,
                    request_id,
                    error[:160],
                )
            request.future.set_result(cleaned)
        return True


client_search_service = ClientSearchService()
