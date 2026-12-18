"""RAG step 5.4a: OpenAI-compatible embeddings client and settings."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.embeddings import (
    MAX_TEXT_CHARS,
    NOT_CONFIGURED_MESSAGE,
    EmbeddingError,
    embed_query,
    embed_texts,
    embeddings_ready,
)


def _settings(**overrides) -> Settings:
    values: dict = {
        "embeddings_model": "text-embedding-3-small",
        "embeddings_base_url": "https://emb.example.com/v1/",
        "embeddings_api_key": "emb-secret-key",
        "embeddings_dimensions": 3,
        "embeddings_batch_size": 2,
        "embeddings_max_texts": 10,
        "embeddings_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _vector_for(text: str) -> list[float]:
    code = ord(text[0]) if text else 0
    return [float(code), float(len(text)), 0.5]


def test_embeddings_settings_defaults_and_env_names(monkeypatch) -> None:
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_MODEL", "m-embed")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_BASE_URL", " https://embed.local/v1/ ")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_API_KEY", "secret")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_DIMENSIONS", "768")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_BATCH_SIZE", "16")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_MAX_TEXTS", "64")
    settings = Settings(_env_file=None)
    assert settings.embeddings_model == "m-embed"
    assert settings.embeddings_base_url == "https://embed.local/v1"
    assert settings.embeddings_api_key == "secret"
    assert settings.embeddings_dimensions == 768
    assert settings.embeddings_timeout_seconds == 12.5
    assert settings.embeddings_batch_size == 16
    assert settings.embeddings_max_texts == 64

    for name in (
        "SYNCHRO_EMBEDDINGS_MODEL",
        "SYNCHRO_EMBEDDINGS_BASE_URL",
        "SYNCHRO_EMBEDDINGS_API_KEY",
        "SYNCHRO_EMBEDDINGS_DIMENSIONS",
        "SYNCHRO_EMBEDDINGS_TIMEOUT_SECONDS",
        "SYNCHRO_EMBEDDINGS_BATCH_SIZE",
        "SYNCHRO_EMBEDDINGS_MAX_TEXTS",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(_env_file=None)
    assert defaults.embeddings_model == ""
    assert defaults.embeddings_base_url == ""
    assert defaults.embeddings_api_key == ""
    assert defaults.embeddings_dimensions == 1536
    assert defaults.embeddings_timeout_seconds == 30.0
    assert defaults.embeddings_batch_size == 32
    assert defaults.embeddings_max_texts == 256

    with pytest.raises(ValueError):
        Settings(embeddings_batch_size=0)
    with pytest.raises(ValueError):
        Settings(embeddings_batch_size=129)


def test_embeddings_ready_and_not_configured_error() -> None:
    assert embeddings_ready(_settings()) is True
    assert embeddings_ready(_settings(embeddings_api_key="")) is True
    assert (
        embeddings_ready(
            _settings(
                embeddings_model="",
                embeddings_base_url="https://embed.example.com/v1",
                ai_base_url="",
            )
        )
        is False
    )
    assert (
        embeddings_ready(
            _settings(
                embeddings_model="m",
                embeddings_base_url="",
                ai_base_url="https://ai.example.com/v1",
            )
        )
        is True
    )
    assert (
        embeddings_ready(_settings(embeddings_model="m", embeddings_base_url="", ai_base_url=""))
        is False
    )


async def test_embed_texts_empty_list_returns_empty_even_when_not_configured() -> None:
    settings = _settings(embeddings_model="", embeddings_base_url="", ai_base_url="")
    assert await embed_texts(settings, []) == []


async def test_embed_texts_not_configured_raises_clear_error() -> None:
    settings = _settings(embeddings_model="", embeddings_base_url="", ai_base_url="")
    with pytest.raises(EmbeddingError, match="эмбеддинги не настроены") as exc:
        await embed_texts(settings, ["text"])
    assert str(exc.value) == NOT_CONFIGURED_MESSAGE

    no_url = _settings(embeddings_base_url="", ai_base_url="")
    with pytest.raises(EmbeddingError, match="эмбеддинги не настроены"):
        await embed_texts(no_url, ["text"])


async def test_embed_texts_payload_order_and_batches() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": body,
            }
        )
        data = [
            {"index": index, "embedding": _vector_for(text)}
            for index, text in enumerate(body["input"])
        ]
        data.reverse()  # provider order must not matter; `index` defines it
        return httpx.Response(200, json={"data": data})

    settings = _settings(embeddings_batch_size=2)
    texts = ["alpha", "beta", "gamma", "delta", "epsilon"]
    vectors = await embed_texts(settings, texts, transport=httpx.MockTransport(handler))

    assert vectors == [_vector_for(text) for text in texts]
    assert [call["body"]["input"] for call in calls] == [
        ["alpha", "beta"],
        ["gamma", "delta"],
        ["epsilon"],
    ]
    assert all(call["url"] == "https://emb.example.com/v1/embeddings" for call in calls)
    assert all(call["body"]["model"] == "text-embedding-3-small" for call in calls)
    assert all(set(call["body"]) == {"model", "input"} for call in calls)
    assert all(call["headers"]["authorization"] == "Bearer emb-secret-key" for call in calls)
    assert all(call["headers"]["content-type"].startswith("application/json") for call in calls)


async def test_embed_texts_uses_ai_base_url_fallback_and_truncates_long_texts() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append({"url": str(request.url), "body": body})
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 2.0, 3.0]}]},
        )

    settings = _settings(
        embeddings_base_url="",
        ai_base_url="https://ai.example.com/v1/",
        embeddings_batch_size=32,
    )
    long_text = "x" * (MAX_TEXT_CHARS + 500)
    vectors = await embed_texts(settings, [long_text], transport=httpx.MockTransport(handler))
    assert vectors == [[1.0, 2.0, 3.0]]
    assert calls[0]["url"] == "https://ai.example.com/v1/embeddings"
    sent = calls[0]["body"]["input"][0]
    assert len(sent) == MAX_TEXT_CHARS
    assert sent == long_text[:MAX_TEXT_CHARS]


async def test_embeddings_api_key_precedence_and_optional_authorization() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.headers))
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]},
        )

    own = _settings(embeddings_api_key="own-key", ai_api_key=SecretStr("ai-key"))
    await embed_texts(own, ["a"], transport=httpx.MockTransport(handler))
    assert seen[-1]["authorization"] == "Bearer own-key"

    fallback = _settings(embeddings_api_key="", ai_api_key=SecretStr("ai-key"))
    await embed_texts(fallback, ["a"], transport=httpx.MockTransport(handler))
    assert seen[-1]["authorization"] == "Bearer ai-key"

    keyless = _settings(embeddings_api_key="", ai_api_key=None)
    await embed_texts(keyless, ["a"], transport=httpx.MockTransport(handler))
    assert "authorization" not in seen[-1]


async def test_embed_query_returns_single_vector() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["input"] == ["поисковый запрос"]
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.25, 0.5, 0.75]}]},
        )

    settings = _settings(embeddings_dimensions=3)
    assert await embed_query(
        settings, "поисковый запрос", transport=httpx.MockTransport(handler)
    ) == [0.25, 0.5, 0.75]


async def test_embed_texts_rejects_too_many_texts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no HTTP call expected")

    settings = _settings(embeddings_max_texts=2)
    with pytest.raises(EmbeddingError, match="максимум 2"):
        await embed_texts(settings, ["a", "b", "c"], transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(200, json={"data": []}), "пустой ответ"),
        (httpx.Response(200, json={}), "пустой ответ"),
        (
            httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2, 3]}]}),
            "число векторов",
        ),
        (
            httpx.Response(
                200,
                json={
                    "data": [
                        {"index": 0, "embedding": [1, 2]},
                        {"index": 1, "embedding": [1, 2]},
                    ]
                },
            ),
            "размерност",
        ),
        (
            httpx.Response(
                200,
                json={
                    "data": [
                        {"index": 0, "embedding": [1, "bad", 3]},
                        {"index": 1, "embedding": [1, 2, 3]},
                    ]
                },
            ),
            "нечислов",
        ),
        (
            httpx.Response(200, text="{not-json"),
            "некорректный ответ",
        ),
        (
            httpx.Response(500, text="provider body with secret"),
            "HTTP 500",
        ),
    ],
)
async def test_embed_texts_provider_response_errors(response, match) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    settings = _settings(embeddings_batch_size=2)
    with pytest.raises(EmbeddingError, match=match) as exc:
        await embed_texts(settings, ["one", "two"], transport=httpx.MockTransport(handler))
    # Error text never contains the API key or provider body.
    assert "emb-secret-key" not in str(exc.value)
    assert "provider body" not in str(exc.value)


async def test_embed_texts_rejects_non_finite_values() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b'{"data":[{"index":0,"embedding":[1.0, NaN, 3.0]}]}',
            headers={"Content-Type": "application/json"},
        )

    settings = _settings(embeddings_batch_size=1)
    with pytest.raises(EmbeddingError, match="нечислов"):
        await embed_texts(settings, ["one"], transport=httpx.MockTransport(handler))


async def test_embed_texts_handles_timeout_without_leaking_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    settings = _settings()
    with pytest.raises(EmbeddingError, match="вовремя") as exc:
        await embed_texts(settings, ["one"], transport=httpx.MockTransport(handler))
    assert "emb-secret-key" not in str(exc.value)


async def test_embed_texts_handles_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    settings = _settings()
    with pytest.raises(EmbeddingError, match="недоступен"):
        await embed_texts(settings, ["one"], transport=httpx.MockTransport(handler))


def test_constants_and_error_are_safe() -> None:
    assert MAX_TEXT_CHARS == 8000
    error = EmbeddingError(NOT_CONFIGURED_MESSAGE)
    assert str(error) == "эмбеддинги не настроены"
