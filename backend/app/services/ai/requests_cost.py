from __future__ import annotations

import logging
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

# Short, dedicated timeout so an exact-cost lookup (a read-only request after a
# turn) can never stall the response path for long even if the provider is slow.
LOOKUP_TIMEOUT_SECONDS = 15.0


def is_aitunnel_host(base_url: str) -> bool:
    """True when the provider base URL hosts AITunnel (api.aitunnel.ru)."""
    host = (urlsplit((base_url or "").strip()).hostname or "").lower()
    return host == "api.aitunnel.ru" or host.endswith(".aitunnel.ru")


async def fetch_aitunnel_request_cost_rub(
    base_url: str,
    api_key: str,
    request_id: str,
    *,
    timeout_seconds: float = LOOKUP_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> float | None:
    """Best-effort exact per-request cost (RUB) from AITunnel.

    Reads ``GET {base_url}/aitunnel/requests/{request_id}`` and returns its
    numeric ``cost_rub`` field, which is the provider's ACTUAL billing for that
    request. Returns ``None`` (never raises) on any failure — a non-AITunnel
    host, a missing id, a non-200 response, a malformed body or a network error
    — so the caller keeps its estimate. The API key is never logged. ``transport``
    is optional and only used by tests to avoid a real network call.
    """
    if is_aitunnel_host(base_url) is False:
        return None
    if not request_id:
        return None
    url = f"{base_url.rstrip('/')}/aitunnel/requests/{request_id}"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=10.0), transport=transport
        ) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError:
        logger.warning("aitunnel exact-cost lookup network error", exc_info=True)
        return None
    if response.status_code != 200:
        logger.warning(
            "aitunnel exact-cost lookup rejected status=%s request_id=%s",
            response.status_code,
            request_id,
        )
        return None
    try:
        data = response.json()
    except ValueError:
        logger.warning("aitunnel exact-cost lookup returned non-JSON", exc_info=True)
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("cost_rub")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value), 6)
