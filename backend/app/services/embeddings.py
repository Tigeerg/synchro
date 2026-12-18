"""OpenAI-compatible embeddings client for RAG (Step 5.4a).

Configuration lives in ``Settings`` (``SYNCHRO_EMBEDDINGS_*``); with an empty
model embeddings are disabled. Requests go to ``POST {base_url}/embeddings``
with ``{"model": ..., "input": [...]}`` in bounded batches. Errors are mapped to
``EmbeddingError`` with short safe messages: API keys, document texts and
provider response bodies are never logged or exposed.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from typing import Any

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 8000
NOT_CONFIGURED_MESSAGE = "эмбеддинги не настроены"


class EmbeddingError(Exception):
    """Safe user/log-facing embeddings error (no key or response body)."""


def _secret_text(value: object) -> str:
    if value is None:
        return ""
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        try:
            value = getter()
        except Exception:  # noqa: BLE001 - tolerate unusual secret wrappers
            return ""
    return str(value).strip()


def _model(settings: Settings) -> str:
    return str(getattr(settings, "embeddings_model", "") or "").strip()


def _base_url(settings: Settings) -> str:
    own = str(getattr(settings, "embeddings_base_url", "") or "").strip()
    if own:
        return own.rstrip("/")
    return str(getattr(settings, "ai_base_url", "") or "").strip().rstrip("/")


def _api_key(settings: Settings) -> str:
    own = _secret_text(getattr(settings, "embeddings_api_key", ""))
    if own:
        return own
    value = getattr(settings, "ai_api_key_value", None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return _secret_text(getattr(settings, "ai_api_key", None))


def _headers(settings: Settings) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = _api_key(settings)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def embeddings_ready(settings: Settings) -> bool:
    """True when a model is set and a base URL resolves (own or ai_base_url)."""
    return bool(_model(settings) and _base_url(settings))


def _parse_embeddings(payload: Any, *, count: int, dimensions: int) -> list[list[float]]:
    if not isinstance(payload, dict):
        raise EmbeddingError("провайдер эмбеддингов вернул некорректный ответ")
    data = payload.get("data")
    if data is None or data == []:
        raise EmbeddingError("провайдер эмбеддингов вернул пустой ответ")
    if not isinstance(data, list):
        raise EmbeddingError("провайдер эмбеддингов вернул некорректный ответ")
    if len(data) != count:
        raise EmbeddingError(
            "провайдер эмбеддингов вернул неверное число векторов: "
            f"ожидалось {count}, получено {len(data)}"
        )
    ordered: list[list[float] | None] = [None] * count
    for position, item in enumerate(data):
        if not isinstance(item, dict):
            raise EmbeddingError("провайдер эмбеддингов вернул некорректный ответ")
        raw_index = item.get("index", position)
        if (
            isinstance(raw_index, bool)
            or not isinstance(raw_index, int)
            or raw_index < 0
            or raw_index >= count
            or ordered[raw_index] is not None
        ):
            raise EmbeddingError("провайдер эмбеддингов вернул некорректные индексы векторов")
        embedding = item.get("embedding")
        if not isinstance(embedding, list):
            raise EmbeddingError("провайдер эмбеддингов вернул некорректный вектор")
        if len(embedding) != dimensions:
            raise EmbeddingError(
                "провайдер эмбеддингов вернул вектор неверной размерности: "
                f"ожидалось {dimensions}, получено {len(embedding)}"
            )
        vector: list[float] = []
        for value in embedding:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingError("провайдер эмбеддингов вернул нечисловые значения вектора")
            number = float(value)
            if not math.isfinite(number):
                raise EmbeddingError("провайдер эмбеддингов вернул нечисловые значения вектора")
            vector.append(number)
        ordered[raw_index] = vector
    if any(item is None for item in ordered):
        raise EmbeddingError("провайдер эмбеддингов вернул некорректные индексы векторов")
    return [item for item in ordered if item is not None]


def _prepare_texts(texts: Sequence[str], max_texts: int) -> list[str]:
    prepared = [("" if text is None else str(text))[:MAX_TEXT_CHARS] for text in texts]
    if len(prepared) > max_texts:
        raise EmbeddingError(
            f"слишком много текстов для эмбеддингов за один вызов: максимум {max_texts}"
        )
    return prepared


def _int_setting(settings: Settings, name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _float_setting(settings: Settings, name: str, default: float) -> float:
    try:
        value = float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


async def embed_texts(
    settings: Settings,
    texts: Sequence[str],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[list[float]]:
    """Return embedding vectors for ``texts`` in the same order as the input."""
    if not texts:
        return []
    if not embeddings_ready(settings):
        raise EmbeddingError(NOT_CONFIGURED_MESSAGE)

    model = _model(settings)
    base_url = _base_url(settings)
    dimensions = _int_setting(settings, "embeddings_dimensions", 1536)
    if dimensions <= 0:
        raise EmbeddingError("некорректная размерность эмбеддингов")
    batch_size = max(1, min(_int_setting(settings, "embeddings_batch_size", 32), 128))
    max_texts = max(1, _int_setting(settings, "embeddings_max_texts", 256))
    timeout = _float_setting(settings, "embeddings_timeout_seconds", 30.0)
    prepared = _prepare_texts(texts, max_texts)

    url = f"{base_url}/embeddings"
    headers = _headers(settings)
    vectors: list[list[float]] = []
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            for start in range(0, len(prepared), batch_size):
                batch = prepared[start : start + batch_size]
                response = await client.post(
                    url,
                    headers=headers,
                    json={"model": model, "input": batch},
                )
                if not (200 <= response.status_code < 300):
                    logger.warning(
                        "embeddings_http_error",
                        extra={"status_code": response.status_code},
                    )
                    raise EmbeddingError(
                        f"провайдер эмбеддингов вернул ошибку HTTP {response.status_code}"
                    )
                try:
                    payload = response.json()
                except ValueError:
                    logger.warning("embeddings_invalid_json")
                    raise EmbeddingError(
                        "провайдер эмбеддингов вернул некорректный ответ"
                    ) from None
                vectors.extend(_parse_embeddings(payload, count=len(batch), dimensions=dimensions))
    except httpx.TimeoutException:
        logger.warning("embeddings_request_timeout")
        raise EmbeddingError("провайдер эмбеддингов не ответил вовремя") from None
    except httpx.HTTPError:
        logger.warning("embeddings_request_failed")
        raise EmbeddingError("провайдер эмбеддингов недоступен") from None
    return vectors


async def embed_query(
    settings: Settings,
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[float]:
    """Embed one search query (convenience wrapper around ``embed_texts``)."""
    vectors = await embed_texts(settings, [text], transport=transport)
    if not vectors:
        raise EmbeddingError("провайдер эмбеддингов вернул пустой ответ")
    return vectors[0]
