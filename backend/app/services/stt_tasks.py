from __future__ import annotations

import asyncio
import logging
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.stt_task import SttTask
from app.models.stt_usage import STTUsage
from app.services import stt
from app.services.stt import STTUnavailableError

logger = logging.getLogger(__name__)

# Long STT is chunked so every piece fits the recognition engine's per-request
# limit (Yandex short audio ~1 MB / ~30 s at 16 kHz mono). Chunks are recognized
# serially; segment timings are offset by the absolute chunk start so the merged
# result carries correct start_ms/end_ms across the whole recording.
CHUNK_SECONDS = 30


def split_pcm(
    pcm: bytes,
    sample_rate: int,
    chunk_seconds: int = CHUNK_SECONDS,
    max_chunk_bytes: int | None = None,
) -> list[tuple[int, int, bytes]]:
    """Split raw 16-bit little-endian mono PCM into (start_ms, end_ms, chunk).

    Every chunk is at most ``chunk_seconds`` long (and no larger than
    ``max_chunk_bytes`` when given) so it stays within the engine's per-request
    limit. ``start_ms``/``end_ms`` are absolute offsets in the full recording;
    the caller adds them to merged segment timings.
    """
    bytes_per_second = sample_rate * 2
    chunk_bytes = bytes_per_second * chunk_seconds
    if max_chunk_bytes is not None:
        chunk_bytes = min(chunk_bytes, max_chunk_bytes)
    if chunk_bytes <= 0:
        chunk_bytes = 1
    total = len(pcm)
    chunks: list[tuple[int, int, bytes]] = []
    pos = 0
    while pos < total:
        end = min(pos + chunk_bytes, total)
        start_ms = round(pos * 1000 / bytes_per_second)
        end_ms = round(end * 1000 / bytes_per_second)
        chunks.append((start_ms, end_ms, pcm[pos:end]))
        pos = end
    return chunks


def build_result(texts: list[tuple[int, int, str]], language: str) -> dict:
    """Merge per-chunk (start_ms, end_ms, text) into the task result payload.

    ``start_ms``/``end_ms`` already carry the absolute chunk offset, so merged
    segment timings stay correct across the whole recording. Chunks that
    recognized nothing are dropped.
    """
    kept = [(start_ms, end_ms, text) for start_ms, end_ms, text in texts if text]
    segments = [
        {"start_ms": start_ms, "end_ms": end_ms, "text": text} for start_ms, end_ms, text in kept
    ]
    text = " ".join(text for _, _, text in kept).strip()
    return {"text": text, "language": language, "segments": segments}


def cleanup_audio(audio_path: str | None) -> None:
    """Delete a temp audio file and its (now empty) directory, best-effort."""
    if not audio_path:
        return
    try:
        path = Path(audio_path)
        if path.is_file():
            path.unlink(missing_ok=True)
        parent = path.parent
        if parent.is_dir():
            parent.rmdir()
    except OSError:  # best-effort cleanup must never break the task
        logger.warning("stt_temp_cleanup_failed", exc_info=True)


async def process_stt_task(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    task_id: uuid.UUID,
    user_id: uuid.UUID,
    sample_rate: int,
) -> None:
    """Run one long-recognition job to completion in the background.

    Opens its own DB session, independent of the request that created the task,
    so the job never blocks or is torn down with its request. Every failure is
    captured into the task's ``failed`` status and the temp audio file is
    always removed.
    """
    async with session_factory() as session:
        task = await session.get(SttTask, task_id)
        # Owner filter: never touch another user's task, and skip deleted/cancelled.
        if task is None or task.user_id != user_id or task.status != "pending":
            return
        task.status = "processing"
        await session.commit()

        try:
            pcm = await _read_audio(task.audio_path)
            result, fragments = await _recognize_chunks(settings, pcm, sample_rate)
            # Meter BEFORE marking the task done: "done" must imply the usage
            # row is already committed, otherwise a client that polls "done"
            # can observe the task before the ledger write (flaky race).
            try:
                await _meter(session, settings, user_id, sample_rate, pcm)
            except Exception:  # noqa: BLE001 - metering must never fail recognition
                logger.exception("stt_meter_failed")
            task.status = "done"
            task.result_json = result
            task.fragment_count = fragments
            task.error = None
            await session.commit()
        except STTUnavailableError as exc:
            task.status = "failed"
            task.error = str(exc)
            task.result_json = None
            await session.commit()
        finally:
            cleanup_audio(task.audio_path)
            task.audio_path = None
            await session.commit()


async def run_bounded(
    semaphore: asyncio.Semaphore,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    task_id: uuid.UUID,
    user_id: uuid.UUID,
    sample_rate: int,
) -> None:
    """Run a recognition job under a shared concurrency cap (never raises)."""
    async with semaphore:
        try:
            await process_stt_task(settings, session_factory, task_id, user_id, sample_rate)
        except Exception:  # noqa: BLE001 - a background job must never crash silently
            logger.exception("stt_task_crashed", extra={"task_id": str(task_id)})


async def _read_audio(audio_path: str | None) -> bytes:
    if not audio_path:
        return b""
    return await asyncio.to_thread(Path(audio_path).read_bytes)


async def _recognize_chunks(settings: Settings, pcm: bytes, sample_rate: int) -> tuple[dict, int]:
    """Recognize the full PCM chunk-by-chunk and merge text and segments."""
    chunks = split_pcm(pcm, sample_rate, CHUNK_SECONDS, settings.stt_max_bytes)
    texts: list[tuple[int, int, str]] = []
    for start_ms, end_ms, chunk in chunks:
        text = await stt.recognize(settings, chunk, sample_rate, lang=settings.yandex_stt_lang)
        texts.append((start_ms, end_ms, text))
    result = build_result(texts, settings.yandex_stt_lang)
    fragments = sum(1 for _, _, text in texts if text)
    return result, fragments


async def _meter(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    sample_rate: int,
    pcm: bytes,
) -> None:
    """Record SpeechKit recognition spend into the shared usage ledger.

    Mirrors the TTS metering pattern (provider/seconds/cost_rub) using the
    per-minute price; recognition is billed by the amount of audio, so it is
    metered by whole PCM seconds. Local/mock engines are not metered.
    """
    seconds = len(pcm) // (sample_rate * 2) if sample_rate > 0 else 0
    if seconds <= 0:
        return
    cost = round(
        seconds / 60 * settings.yandex_stt_price_per_minute * settings.price_markup,
        6,
    )
    session.add(
        STTUsage(
            user_id=user_id,
            provider="yandex",
            seconds=seconds,
            cost_rub=Decimal(str(cost)),
        )
    )
    await session.commit()
