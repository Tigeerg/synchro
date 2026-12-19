"""HTTP client for the isolated parser service (stage 12b, H2).

The backend posts already-extracted file bytes to the ``parser`` container via
``SYNCHRO_PARSER_URL``. When no URL is configured callers keep using local
isolated subprocesses (development and tests).
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import Settings

PARSER_UNAVAILABLE_MESSAGE = "сервис обработки файлов недоступен"
_RETRYABLE_STATUSES = frozenset({502, 503, 504})


class ParserUnavailableError(RuntimeError):
    """The parser service is unreachable or rejected the request.

    ``status_code`` is the HTTP status returned by the parser (``None`` for a
    transport failure/timeout). The message is user-safe: either the default
    "service unavailable" text or the clear ``detail`` returned by the parser.
    """

    def __init__(self, message: str | None = None, *, status_code: int | None = None) -> None:
        super().__init__(message or PARSER_UNAVAILABLE_MESSAGE)
        self.status_code = status_code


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


async def call_parser(
    path: str,
    payload: dict[str, Any],
    settings: Settings,
    *,
    retry: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """POST ``payload`` to the parser service and return its JSON response.

    Only idempotent reads pass ``retry=True``: one extra attempt is made after a
    timeout, network error or 502/503/504 response. Edits never retry so a
    timed-out write cannot be applied twice.
    """
    base_url = (settings.parser_url or "").strip().rstrip("/")
    if not base_url:
        raise ParserUnavailableError()
    url = f"{base_url}/{path.lstrip('/')}"
    timeout = float(settings.extract_timeout) + 10.0
    attempts = 2 if retry else 1

    response: httpx.Response | None = None
    for attempt in range(attempts):
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                response = await client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            if attempt + 1 < attempts:
                continue
            raise ParserUnavailableError() from exc
        except (httpx.TransportError, OSError) as exc:
            if attempt + 1 < attempts:
                continue
            raise ParserUnavailableError() from exc

        if response.status_code in _RETRYABLE_STATUSES and attempt + 1 < attempts:
            continue
        break

    assert response is not None  # the loop either returns a response or raises
    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError as exc:
            raise ParserUnavailableError() from exc
        if not isinstance(data, dict):
            raise ParserUnavailableError()
        return data

    detail = _error_detail(response)
    if response.status_code in _RETRYABLE_STATUSES or response.status_code >= 500:
        raise ParserUnavailableError(
            detail or PARSER_UNAVAILABLE_MESSAGE, status_code=response.status_code
        )
    raise ParserUnavailableError(
        detail or f"ошибка сервиса обработки файлов ({response.status_code})",
        status_code=response.status_code,
    )
