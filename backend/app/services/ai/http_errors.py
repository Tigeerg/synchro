from __future__ import annotations

import logging

from app.services.ai.base import ProviderError

logger = logging.getLogger(__name__)


def provider_http_error(status_code: int, body: str) -> ProviderError:
    """Map an HTTP failure to a safe error without leaking the response body.

    Provider bodies can echo prompt fragments or account details, so only the status
    and payload size are logged.
    """
    logger.warning("provider returned HTTP %s (%s bytes)", status_code, len(body))
    if status_code == 429:
        return ProviderError("Провайдер временно ограничил запросы. Попробуйте через минуту.")
    if status_code >= 500:
        return ProviderError("Провайдер временно недоступен. Попробуйте позже.")
    return ProviderError(f"Провайдер отклонил запрос (HTTP {status_code}).")
