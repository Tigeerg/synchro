from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.stt_usage import STTUsage

logger = logging.getLogger(__name__)


def stt_seconds_from_pcm(pcm: bytes, sample_rate: int) -> int:
    """Whole seconds of raw 16-bit little-endian mono PCM audio.

    Speech recognition is metered by the amount of audio sent to the engine, so
    the PCM byte length (2 bytes/sample) is converted to whole seconds.
    """
    if sample_rate <= 0 or not pcm:
        return 0
    return len(pcm) // (sample_rate * 2)


async def record_stt_usage(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    seconds: int,
    provider: str = "yandex",
) -> None:
    """Best-effort meter a real server speech recognition call.

    Inserts one ``STTUsage`` row for the user. When no per-minute price is
    configured the row is still recorded with ``cost_rub`` 0 so the owner can
    see that audio was recognized. Metering must never break recognition, so
    any failure is logged and swallowed.
    """
    if seconds <= 0:
        return
    # Speech runs on our server key, so we charge the provider's actual cost x
    # price_markup (never at or below cost).
    cost = round(seconds / 60 * settings.yandex_stt_price_per_minute * settings.price_markup, 6)
    try:
        session.add(
            STTUsage(
                user_id=user_id,
                provider=provider,
                seconds=seconds,
                cost_rub=Decimal(str(cost)),
            )
        )
        await session.commit()
    except Exception:  # noqa: BLE001 - metering must never break recognition
        logger.exception("stt_usage_record_failed")
        await session.rollback()
