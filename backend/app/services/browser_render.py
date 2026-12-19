"""HTTP client for the isolated browser renderer service (stage 11).

The backend never launches Chromium itself: it validates the URL with the same
SSRF guard as ``fetch_url`` and posts a render request to the ``browser``
container via ``SYNCHRO_BROWSER_URL``.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.services.errors import ValidationError


class BrowserError(Exception):
    """User-safe failure from the browser service."""


def _error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()[:1000]
        if detail is not None:
            return str(detail)[:1000]
    text = (response.text or "").strip()
    return text[:1000]


async def render_page(
    url: str,
    *,
    max_chars: int = 6000,
    screenshot: bool = False,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Render a public http(s) page through the browser service."""
    from app.services.url_fetch import _ensure_safe_url

    try:
        await _ensure_safe_url(url)
    except ValidationError as exc:
        raise BrowserError(str(exc)) from exc

    resolved_settings = settings or get_settings()
    base_url = (resolved_settings.browser_url or "").strip().rstrip("/")
    if not base_url or not resolved_settings.browser_ready:
        raise BrowserError("Браузер не подключён: задайте SYNCHRO_BROWSER_URL")

    timeout_seconds = int(resolved_settings.browser_timeout_seconds)
    requested_max = max(1, int(max_chars))
    payload = {
        "url": url,
        "timeout_seconds": timeout_seconds,
        "max_text_chars": requested_max,
        "want_screenshot": bool(screenshot),
    }
    try:
        async with httpx.AsyncClient(
            timeout=timeout_seconds + 5,
            transport=transport,
        ) as client:
            response = await client.post(f"{base_url}/render", json=payload)
    except httpx.TimeoutException as exc:
        raise BrowserError(f"страница не ответила за {timeout_seconds} с") from exc
    except (httpx.ConnectError, httpx.NetworkError, OSError) as exc:
        raise BrowserError("сервис браузера недоступен") from exc

    if response.status_code == 503:
        raise BrowserError("слишком много запросов, повторите позже")
    if response.status_code == 504:
        raise BrowserError(f"страница не ответила за {timeout_seconds} с")
    if response.status_code == 400:
        raise BrowserError(_error_detail(response) or "некорректный запрос к браузеру")
    if response.status_code >= 500:
        raise BrowserError("сервис браузера недоступен")
    if response.status_code >= 400:
        raise BrowserError(
            _error_detail(response) or f"сервис браузера вернул ошибку {response.status_code}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise BrowserError("сервис браузера вернул некорректный ответ") from exc
    if not isinstance(data, dict):
        raise BrowserError("сервис браузера вернул некорректный ответ")

    final_url = str(data.get("url") or url)
    raw_text = str(data.get("text") or "")
    text = raw_text[:requested_max]
    truncated = bool(data.get("truncated")) or len(raw_text) > requested_max
    raw_errors = data.get("console_errors")
    console_errors = (
        [str(item)[:500] for item in raw_errors[:20] if item is not None]
        if isinstance(raw_errors, list)
        else []
    )
    result: dict[str, Any] = {
        "url": final_url,
        "final_url": final_url,
        "title": str(data.get("title") or ""),
        "text": text,
        "console_errors": console_errors,
        "truncated": truncated,
        "http_status": int(data.get("http_status") or 0),
    }
    if screenshot:
        screenshot_value = data.get("screenshot_base64")
        result["screenshot_base64"] = (
            screenshot_value if isinstance(screenshot_value, str) and screenshot_value else None
        )
    return result
