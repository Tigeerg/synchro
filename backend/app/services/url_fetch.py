"""SSRF-safe plain-text URL fetch for the assistant (OpenCode-style webfetch).

The model can pull JSON/XML/text data (e.g. World Bank API) without a browser:
only http(s), public IPs, bounded redirects, size and timeout. No auth headers,
no cookies, no credentials in the URL.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from app.services.errors import ValidationError

_MAX_BYTES = 1_500_000
_TIMEOUT = 15.0
_MAX_REDIRECTS = 3
_ALLOWED_PREFIXES = ("text/", "application/json", "application/xml", "application/xhtml")


def _disallowed_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True
    # `is_global` is the positive allow-list: it excludes private/loopback/
    # link-local/reserved/multicast AND shared CGNAT space (100.64.0.0/10) that a
    # blacklist of `is_private` alone misses.
    return not address.is_global


async def _ensure_safe_url(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise ValidationError("url must be an http(s) address")
    if parts.username or parts.password:
        raise ValidationError("url must not contain credentials")
    try:
        literal = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    if literal is not None:
        if _disallowed_ip(literal):
            raise ValidationError("url points to a private address")
        return
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError("url host does not resolve") from exc
    for info in infos:
        if _disallowed_ip(info[4][0]):
            raise ValidationError("url points to a private address")


async def fetch_text(url: str, *, max_chars: int = 3500) -> tuple[str, bool]:
    """Fetch a URL and return (text, truncated) with SSRF/size protection."""
    current = url
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            await _ensure_safe_url(current)
            async with client.stream(
                "GET",
                current,
                headers={
                    "User-Agent": "SynchroFetch/1.0",
                    "Accept": "application/json, text/*, */*",
                },
            ) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise ValidationError("redirect without a location")
                    current = str(httpx.URL(current).join(location))
                    continue
                if response.status_code >= 400:
                    raise ValidationError(f"remote server returned HTTP {response.status_code}")
                content_type = (response.headers.get("content-type") or "").lower()
                if content_type and not content_type.startswith(_ALLOWED_PREFIXES):
                    raise ValidationError(
                        f"unsupported content type: {content_type.split(';', 1)[0]}"
                    )
                buffer = bytearray()
                async for chunk in response.aiter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > _MAX_BYTES:
                        raise ValidationError("response is too large")
                text = bytes(buffer).decode("utf-8", errors="replace")
                truncated = len(text) > max_chars
                return text[:max_chars], truncated
    raise ValidationError("too many redirects")
