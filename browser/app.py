"""Isolated read-only browser renderer (stage 11).

A separate container with Playwright/Chromium renders public JS pages and
returns the final URL, title, visible body text, console/page errors and an
optional PNG screenshot. It only opens pages: no clicks, typing, forms,
downloads or persistent profile. All navigation and subresource requests are
SSRF-filtered (http/https/data only, public addresses only), and Playwright is
imported lazily so the validation helpers can be tested without it.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import os
import socket
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 20
MAX_TIMEOUT_SECONDS = 60
DEFAULT_MAX_TEXT_CHARS = 6000
MAX_TEXT_CHARS = 20000
MAX_CONSOLE_ERRORS = 20
MAX_CONSOLE_ENTRY_CHARS = 500
_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})


class RenderRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    timeout_seconds: int = Field(
        default=DEFAULT_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS
    )
    max_text_chars: int = Field(default=DEFAULT_MAX_TEXT_CHARS, ge=1, le=MAX_TEXT_CHARS)
    want_screenshot: bool = False

    def __getitem__(self, key: str) -> Any:  # convenience for dict-style callers
        return getattr(self, key)


def _disallowed_ip(value: str) -> bool:
    """Same positive allow-list policy as backend ``url_fetch._disallowed_ip``."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True
    return not address.is_global


def _host_from_value(value: str) -> str | None:
    raw = value.strip()
    if not raw:
        return None
    if "://" in raw:
        parts = urlsplit(raw)
        if parts.scheme.lower() not in ("http", "https"):
            return None
        if parts.username or parts.password:
            return None
        return parts.hostname
    candidate = raw
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        pass
    if ":" in raw and not raw.startswith("["):
        before, _, after = raw.partition(":")
        # e.g. javascript:alert(1) / mailto:user@example.com, but keep host:port.
        if before.isalpha() and not after.isdigit():
            return None
    parts = urlsplit("//" + raw)
    if parts.username or parts.password:
        return None
    return parts.hostname


def is_public_url_host(value: str) -> bool:
    """True when ``value`` is a public http(s) URL or host/IP.

    Synchronous part of the SSRF guard: rejects non-http(s), userinfo,
    localhost names and non-global literal IPs. DNS resolution is checked by the
    async helpers at render/route time.
    """
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw:
        return False
    if "://" in raw:
        parts = urlsplit(raw)
        if parts.scheme.lower() not in ("http", "https"):
            return False
        if parts.username or parts.password:
            return False
    host = _host_from_value(raw)
    if not host:
        return False
    host = host.rstrip(".").lower()
    if not host or any(ch.isspace() for ch in host):
        return False
    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not _disallowed_ip(str(address))


async def _resolved_public_url(url: str) -> bool:
    """Validate syntax and ensure every resolved address is public."""
    if not is_public_url_host(url):
        return False
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    if not infos:
        return False
    return all(not _disallowed_ip(info[4][0]) for info in infos)


def validate_render_request(payload: Any) -> RenderRequest:
    """Validate and normalize the render request; raises ``ValueError``."""
    if isinstance(payload, RenderRequest):
        request = payload
    else:
        if not isinstance(payload, dict):
            raise ValueError("request body must be a JSON object")  # noqa: TRY004
        try:
            request = RenderRequest.model_validate(payload)
        except Exception as exc:  # pydantic ValidationError is a ValueError
            raise ValueError(str(exc)) from exc
    if not is_public_url_host(request.url):
        raise ValueError("url must be a public http(s) address")
    return request


def _max_concurrency() -> int:
    raw = os.environ.get("BROWSER_MAX_CONCURRENCY", "2")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 2
    return max(1, min(value, 16))


_semaphore: asyncio.Semaphore | None = None
_semaphore_limit = 0


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore, _semaphore_limit
    limit = _max_concurrency()
    if _semaphore is None or _semaphore_limit != limit:
        _semaphore = asyncio.Semaphore(limit)
        _semaphore_limit = limit
    return _semaphore


def _truncate_error(text: str) -> str:
    return str(text or "").strip()[:MAX_CONSOLE_ENTRY_CHARS]


async def _render_with_playwright(request: RenderRequest) -> dict[str, Any]:
    # Lazy import: validation helpers and tests work without Playwright installed.
    from playwright.async_api import async_playwright

    console_errors: list[str] = []

    def add_console_error(text: str) -> None:
        if len(console_errors) >= MAX_CONSOLE_ERRORS:
            return
        cleaned = _truncate_error(text)
        if cleaned:
            console_errors.append(cleaned)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = None
        try:
            context = await browser.new_context(accept_downloads=False)
            page = await context.new_page()

            def on_console(message: Any) -> None:
                if getattr(message, "type", None) == "error":
                    add_console_error(str(getattr(message, "text", "") or ""))

            def on_pageerror(error: Any) -> None:
                message = getattr(error, "message", None) or str(error)
                add_console_error(str(message))

            page.on("console", on_console)
            page.on("pageerror", on_pageerror)

            async def route_handler(route: Any) -> None:
                request_url = str(getattr(route.request, "url", "") or "")
                if request_url.startswith("data:"):
                    await route.continue_()
                    return
                if request_url.startswith(
                    ("http://", "https://")
                ) and await _resolved_public_url(request_url):
                    await route.continue_()
                    return
                await route.abort()

            await page.route("**/*", route_handler)
            timeout_ms = max(1, request.timeout_seconds) * 1000
            response = await page.goto(
                request.url, wait_until="load", timeout=timeout_ms
            )
            try:
                title = str(await page.title() or "")
            except Exception:
                logger.debug("browser title read failed", exc_info=True)
                title = ""
            try:
                text = str(await page.inner_text("body") or "")
            except Exception:
                logger.debug("browser body text read failed", exc_info=True)
                text = ""
            if len(text) > request.max_text_chars:
                text = text[: request.max_text_chars]
            screenshot_base64: str | None = None
            if request.want_screenshot:
                png = await page.screenshot(type="png")
                screenshot_base64 = base64.b64encode(png).decode("ascii")
            return {
                "url": str(page.url or request.url),
                "title": title,
                "text": text,
                "console_errors": console_errors,
                "screenshot_base64": screenshot_base64,
                "http_status": int(response.status) if response is not None else 0,
            }
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    logger.debug("browser context close failed", exc_info=True)
            try:
                await browser.close()
            except Exception:
                logger.debug("browser close failed", exc_info=True)


app = FastAPI(title="Synchro browser renderer")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/render")
async def render(payload: Annotated[dict[str, Any], Body(...)]) -> dict[str, Any]:
    try:
        request = validate_render_request(payload)
        if not await _resolved_public_url(request.url):
            raise ValueError("url must point to a public address")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    semaphore = _get_semaphore()
    if semaphore.locked():
        raise HTTPException(
            status_code=503, detail="слишком много запросов, повторите позже"
        )
    async with semaphore:
        try:
            return await asyncio.wait_for(
                _render_with_playwright(request),
                timeout=request.timeout_seconds,
            )
        except TimeoutError as exc:
            raise HTTPException(
                status_code=504,
                detail=f"страница не ответила за {request.timeout_seconds} с",
            ) from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("browser render failed", exc_info=True)
            raise HTTPException(
                status_code=500, detail="не удалось отрендерить страницу"
            ) from exc
