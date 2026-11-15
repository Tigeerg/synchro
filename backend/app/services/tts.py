from __future__ import annotations

import asyncio
import hashlib
import logging
import subprocess
import tempfile
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from app.core.config import Settings
from app.services.errors import NotFoundError, ServiceError, ValidationError

logger = logging.getLogger(__name__)

# (provider, voice_id, characters, cost_rub) -> None. Invoked (and awaited) once
# per real, cache-missing synthesis so the caller can meter external speech cost
# (currently Yandex SpeechKit). Piper is local/free and is not reported.
UsageSink = Callable[[str, str, int, float], Awaitable[None]]

_VOICE_SUFFIX = ".onnx"
_JSON_TEMPLATE = ".onnx.json"
_CACHE_SIZE = 32
_CACHE_SEP = "\x00"

_YANDEX_PREFIX = "yandex:"
# Stable Yandex SpeechKit voices (ru-RU). id in the API is `yandex:<name>`.
_YANDEX_VOICES = ("alena", "filipp", "jane", "omazh", "zahar", "ermil")
_YANDEX_FORMAT_CONTENT_TYPE = {
    "mp3": "audio/mpeg",
    "oggopus": "audio/ogg",
    "lpcm": "audio/wav",
}

# (piper_path, model_path, text, output_path, timeout_seconds, length_scale) -> None
# Injected so unit tests can stub out the piper subprocess. ``length_scale`` is
# None when the default speech rate is requested.
Runner = Callable[[str, str, str, str, float, float | None], None]

_cache: OrderedDict[str, bytes] = OrderedDict()


class TTSUnavailableError(ServiceError):
    """A TTS provider failed or is disabled; surfaced as 503, never as a 500."""

    status_code = 503
    code = "tts_unavailable"


class TTSTimeoutError(TTSUnavailableError):
    pass


def clear_tts_cache() -> None:
    """Drop cached audio, used by tests to avoid cross-test pollution."""
    _cache.clear()


_RU_NAMES = {
    "dmitri": "Дмитрий",
    "irina": "Ирина",
    "ruslan": "Руслан",
    "denis": "Денис",
}


def _label(voice_id: str) -> str:
    """Human label for a Piper voice id, e.g. ru_RU-dmitri-medium."""
    if voice_id.startswith("ru_RU-"):
        name = voice_id.split("-")[1] if "-" in voice_id else voice_id
        return f"Русский — {_RU_NAMES.get(name, name.title())} (Piper)"
    parts = voice_id.replace("_", " ").replace("-", " ").split()
    return " ".join(part.title() for part in parts)


def _piper_voices(settings: Settings) -> list[dict]:
    """[{id, label}] for voices with both .onnx and .onnx.json in the dir.

    Empty when Piper is disabled (tts_piper_enabled=False).
    """
    if not settings.tts_piper_enabled:
        return []
    voices_dir = Path(settings.tts_voices_dir)
    if not voices_dir.is_dir():
        return []
    items: list[dict] = []
    for path in sorted(voices_dir.glob(f"*{_VOICE_SUFFIX}")):
        voice_id = path.name[: -len(_VOICE_SUFFIX)]
        config = path.with_name(f"{voice_id}{_JSON_TEMPLATE}")
        if not config.is_file():
            continue
        items.append({"id": voice_id, "label": _label(voice_id)})
    return items


def list_voices(settings: Settings, *, yandex: bool = False) -> list[dict]:
    """Return [{id, label}] for Piper voices plus Yandex voices when allowed.

    Yandex voice ids carry the ``yandex:`` prefix so a plain id stays Piper.
    Piper is included only while ``tts_piper_enabled``; Yandex is included only
    when it is configured *and* ``yandex`` is true (the caller gates it by the
    current user's authorization, e.g. owner-only).
    """
    items = _piper_voices(settings)
    if yandex and settings.yandex_tts_enabled:
        for voice in _YANDEX_VOICES:
            items.append({"id": f"{_YANDEX_PREFIX}{voice}", "label": f"Яндекс: {voice}"})
    return items


def _validate_text(settings: Settings, text: str) -> str:
    stripped = text.strip()
    if not stripped:
        raise ValidationError("text must not be empty")
    if len(stripped) > settings.tts_max_chars:
        raise ValidationError(f"text exceeds {settings.tts_max_chars} characters")
    return stripped


def _resolve_provider(settings: Settings, voice: str | None) -> tuple[str, str]:
    """Map a requested voice to (provider, bare_voice_id).

    A ``yandex:`` prefix selects Yandex. An explicit non-prefixed voice selects
    Piper. Only when no voice is given does ``tts_provider`` pick the default.
    """
    if voice is not None:
        if voice.startswith(_YANDEX_PREFIX):
            return "yandex", voice[len(_YANDEX_PREFIX) :]
        return "piper", voice
    if settings.tts_provider == "yandex":
        return "yandex", settings.yandex_tts_voice
    return "piper", settings.tts_default_voice


def _cache_key(provider: str, voice_id: str, text: str, speed: float | None = None) -> str:
    """Hash for the audio cache, including a normalized speed component.

    ``None`` and ``1.0`` collapse to the same component so the default rate and
    an explicit 1.0x both hit the same cache entry (matching the pre-speed
    behaviour). Any other speed yields a distinct key so changing the rate never
    returns stale audio.
    """
    speed_comp = "1" if speed is None else f"{speed:g}"
    return hashlib.sha256(
        f"{provider}{_CACHE_SEP}{voice_id}{_CACHE_SEP}{text}{_CACHE_SEP}{speed_comp}".encode()
    ).hexdigest()


def _run_piper(
    piper_path: str,
    model_path: str,
    text: str,
    output_path: str,
    timeout_seconds: float,
    length_scale: float | None = None,
) -> None:
    argv = [piper_path, "--model", model_path, "--output_file", output_path]
    if length_scale is not None:
        argv += ["--length_scale", f"{length_scale:g}"]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TTSTimeoutError("speech synthesis timed out") from exc
    if completed.returncode != 0:
        # Log only the tool's stderr tail for diagnosability, never the input text.
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[-300:]
        if detail:
            logger.error("piper_failed", extra={"stderr": detail})
        raise TTSUnavailableError("speech synthesis failed")


def _cache_store(key: str, data: bytes) -> None:
    _cache[key] = data
    _cache.move_to_end(key)
    if len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)


def _piper_bytes(
    settings: Settings,
    voice_id: str,
    stripped: str,
    runner: Runner | None,
    speed: float | None = None,
) -> bytes:
    if not settings.tts_enabled:
        raise TTSUnavailableError("speech synthesis is disabled")
    if not settings.tts_piper_enabled:
        raise TTSUnavailableError("piper speech synthesis is disabled")

    available = {item["id"] for item in _piper_voices(settings)}
    if voice_id not in available:
        raise NotFoundError(f"voice {voice_id} is not available")

    # Piper's --length_scale stretches the timeline; 1/speed speeds it up and
    # >1.0 (for slower) slows it. The default rate leaves it unset (None).
    length_scale: float | None = None
    if speed is not None and speed != 1.0:
        length_scale = 1.0 / speed

    key = _cache_key("piper", voice_id, stripped, speed)
    cached = _cache.get(key)
    if cached is not None:
        _cache.move_to_end(key)
        return cached

    if runner is None:
        runner = _run_piper
    model_path = str(Path(settings.tts_voices_dir) / f"{voice_id}{_VOICE_SUFFIX}")
    output_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            output_path = tmp.name
        runner(
            settings.tts_piper_path,
            model_path,
            stripped,
            output_path,
            settings.tts_timeout_seconds,
            length_scale,
        )
        data = Path(output_path).read_bytes()
    finally:
        if output_path:
            Path(output_path).unlink(missing_ok=True)

    _cache_store(key, data)
    return data


def _build_client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.tts_timeout_seconds)


async def _post_yandex(
    client: httpx.AsyncClient,
    url: str,
    data: dict[str, str],
    headers: dict[str, str],
) -> bytes:
    try:
        response = await client.post(url, data=data, headers=headers)
    except httpx.TimeoutException as exc:
        raise TTSUnavailableError("yandex speech synthesis timed out") from exc
    except httpx.HTTPError as exc:
        raise TTSUnavailableError("yandex speech synthesis failed") from exc
    if response.status_code != 200:
        raise TTSUnavailableError(
            f"yandex speech synthesis failed with HTTP {response.status_code}"
        )
    return response.content


async def _yandex_bytes(
    settings: Settings,
    voice_id: str,
    stripped: str,
    http_client: httpx.AsyncClient | None = None,
    on_synthesized: UsageSink | None = None,
    speed: float | None = None,
) -> bytes:
    if not settings.tts_enabled:
        raise TTSUnavailableError("speech synthesis is disabled")
    if not settings.yandex_tts_enabled:
        raise TTSUnavailableError("yandex speech synthesis is not configured")
    if voice_id not in _YANDEX_VOICES:
        raise NotFoundError(f"voice {_YANDEX_PREFIX}{voice_id} is not available")

    key = _cache_key("yandex", voice_id, stripped, speed)
    cached = _cache.get(key)
    if cached is not None:
        _cache.move_to_end(key)
        return cached

    data = {
        "text": stripped,
        "lang": settings.yandex_tts_lang,
        "voice": voice_id,
        "format": settings.yandex_tts_format,
        "folderId": settings.yandex_tts_folder_id,
    }
    if speed is not None and speed != 1.0:
        data["speed"] = f"{speed:g}"
    headers = {"Authorization": f"Api-Key {settings.yandex_tts_api_key.get_secret_value()}"}
    url = settings.yandex_tts_endpoint

    if http_client is not None:
        audio = await _post_yandex(http_client, url, data, headers)
    else:
        client = _build_client(settings)
        async with client:
            audio = await _post_yandex(client, url, data, headers)

    # Only a real (non-cached) Yandex call consumes the budget, so meter it here.
    # Speech runs on our server key, so we charge the provider's actual cost x
    # price_markup (never at or below cost).
    if on_synthesized is not None:
        chars = len(stripped)
        cost = round(
            chars * settings.yandex_tts_price_per_million / 1_000_000 * settings.price_markup,
            6,
        )
        await on_synthesized("yandex", voice_id, chars, cost)

    _cache_store(key, audio)
    return audio


def synthesize(
    settings: Settings,
    text: str,
    voice: str | None = None,
    runner: Runner | None = None,
    speed: float | None = None,
) -> bytes:
    """Synthesize ``text`` with Piper and return WAV bytes (Piper-only).

    Kept as a synchronous Piper convenience so callers that never use Yandex
    stay simple. ``voice`` must be a plain Piper id; a ``yandex:`` voice is
    rejected here and must go through :func:`synthesize_with_type`. ``speed``
    is an optional speech rate (0.1–3.0) forwarded to Piper via ``length_scale``.
    """
    stripped = _validate_text(settings, text)
    provider, voice_id = _resolve_provider(settings, voice)
    if provider != "piper":
        raise TTSUnavailableError("yandex voices must be synthesized via synthesize_with_type")
    return _piper_bytes(settings, voice_id, stripped, runner, speed)


async def synthesize_with_type(
    settings: Settings,
    text: str,
    voice: str | None = None,
    runner: Runner | None = None,
    http_client: httpx.AsyncClient | None = None,
    on_synthesized: UsageSink | None = None,
    allow_yandex: bool = True,
    speed: float | None = None,
) -> tuple[bytes, str]:
    """Synthesize ``text`` and return ``(audio_bytes, content_type)``.

    A ``yandex:`` prefixed voice uses Yandex SpeechKit (HTTP API); a plain id
    (or none) uses Piper. ``http_client`` is injectable for tests; a default
    timeout-bounded client is created otherwise. ``on_synthesized`` is awaited
    once per real Yandex synthesis (cache miss) with ``(provider, voice, chars,
    cost_rub)`` so callers can meter external spending. ``allow_yandex`` gates
    Yandex voices (e.g. to the owner account); Piper is locally disabled by
    ``tts_piper_enabled``. ``speed`` (0.1–3.0) sets the speech rate — Yandex
    ``speed`` for Yandex, Piper ``--length_scale`` (1/speed) for Piper; Yandex
    does not support pitch, so none is exposed here.
    """
    stripped = _validate_text(settings, text)
    provider, voice_id = _resolve_provider(settings, voice)
    if provider == "yandex":
        if not allow_yandex:
            raise TTSUnavailableError("yandex voices are not enabled for this account")
        audio = await _yandex_bytes(
            settings, voice_id, stripped, http_client, on_synthesized, speed
        )
        return audio, _YANDEX_FORMAT_CONTENT_TYPE[settings.yandex_tts_format]
    audio = await asyncio.to_thread(_piper_bytes, settings, voice_id, stripped, runner, speed)
    return audio, "audio/wav"
