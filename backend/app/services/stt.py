from __future__ import annotations

import httpx

from app.core.config import Settings
from app.services.errors import ServiceError


class STTUnavailableError(ServiceError):
    """Server-side speech recognition failed or is not configured (503)."""

    status_code = 503
    code = "stt_unavailable"


async def recognize(
    settings: Settings,
    pcm: bytes,
    sample_rate: int,
    lang: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Transcribe raw 16-bit little-endian PCM via Yandex SpeechKit (lpcm).

    ``pcm`` is mono raw PCM without a container. Returns the recognized text
    (empty string when nothing was recognized).
    """
    key, folder = settings.yandex_search_credentials
    if not settings.stt_ready or not (key and folder):
        raise STTUnavailableError("speech recognition is not configured")
    if not pcm:
        return ""
    if len(pcm) > settings.stt_max_bytes:
        raise STTUnavailableError("audio is too long")

    params = {
        "folderId": folder,
        "lang": lang or settings.yandex_stt_lang,
        "format": "lpcm",
        "sampleRateHertz": str(sample_rate),
    }
    headers = {"Authorization": f"Api-Key {key}"}

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=settings.web_search_timeout_seconds)
    try:
        response = await client.post(  # type: ignore[union-attr]
            settings.yandex_stt_endpoint, params=params, content=pcm, headers=headers
        )
    except httpx.HTTPError as exc:
        raise STTUnavailableError("speech recognition request failed") from exc
    finally:
        if own_client and client is not None:
            await client.aclose()

    if response.status_code != 200:
        raise STTUnavailableError(
            f"speech recognition failed with HTTP {response.status_code}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise STTUnavailableError("speech recognition returned invalid JSON") from exc
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("result") or "").strip()