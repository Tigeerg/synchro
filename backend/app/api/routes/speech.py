from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.tts_usage import TTSUsage
from app.models.user import User
from app.services.stt import recognize
from app.services.stt_usage import record_stt_usage, stt_seconds_from_pcm
from app.services.tts import list_voices, synthesize_with_type

router = APIRouter(prefix="/speech", tags=["speech"])

logger = logging.getLogger(__name__)


class TTSRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None
    # Speech rate for server TTS (Yandex and Piper). 1.0 is the default.
    speed: float | None = Field(default=None, ge=0.1, le=3.0)


class TTSUsageSummary(BaseModel):
    characters: int
    cost_rub: float
    month_characters: int
    month_cost_rub: float


@router.get("/voices")
async def get_voices(
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> dict:
    # Yandex server voices are currently available to the owner only.
    return {"items": list_voices(settings, yandex=user.is_owner)}


@router.get("/stt")
async def get_stt_capabilities(
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> dict:
    """Whether the server can transcribe audio (browser without Web Speech API)."""
    return {"enabled": settings.stt_ready, "sample_rate": settings.stt_sample_rate}


@router.post("/stt")
async def post_stt(
    request: Request,
    sample_rate: int = 16000,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Transcribe raw 16-bit little-endian mono PCM (voice input fallback)."""
    audio = await request.body()
    text = await recognize(settings, audio, sample_rate)
    await record_stt_usage(session, settings, user.id, stt_seconds_from_pcm(audio, sample_rate))
    return {"text": text}


async def _tts_usage_summary(session: AsyncSession, user: User) -> TTSUsageSummary:
    """Aggregate the user's metered server-side TTS spend (total and this month)."""
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = (
        await session.execute(
            select(
                func.coalesce(func.sum(TTSUsage.characters), 0),
                func.coalesce(func.sum(TTSUsage.cost_rub), 0),
            ).where(TTSUsage.user_id == user.id)
        )
    ).one()
    month = (
        await session.execute(
            select(
                func.coalesce(func.sum(TTSUsage.characters), 0),
                func.coalesce(func.sum(TTSUsage.cost_rub), 0),
            ).where(TTSUsage.user_id == user.id, TTSUsage.created_at >= month_start)
        )
    ).one()
    return TTSUsageSummary(
        characters=int(total[0]),
        cost_rub=float(total[1]),
        month_characters=int(month[0]),
        month_cost_rub=float(month[1]),
    )


@router.get("/usage", response_model=TTSUsageSummary)
async def get_speech_usage(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TTSUsageSummary:
    return await _tts_usage_summary(session, user)


@router.post("/tts")
async def post_tts(
    payload: TTSRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> Response:
    # Meter real (non-cached) Yandex synthesis against this user's spend ledger.
    async def record_usage(provider: str, voice: str, characters: int, cost_rub: float) -> None:
        try:
            session.add(
                TTSUsage(
                    user_id=user.id,
                    provider=provider,
                    voice=voice,
                    characters=characters,
                    cost_rub=Decimal(str(cost_rub)),
                )
            )
            await session.commit()
        except Exception:  # noqa: BLE001 - metering must never block synthesis
            logger.exception("tts_usage_record_failed")
            await session.rollback()

    audio, content_type = await synthesize_with_type(
        settings,
        payload.text,
        payload.voice,
        on_synthesized=record_usage,
        allow_yandex=user.is_owner,
        speed=payload.speed,
    )
    suffix = "wav" if content_type == "audio/wav" else "mp3"
    return Response(
        content=audio,
        media_type=content_type,
        headers={"Content-Disposition": f'inline; filename="speech.{suffix}"'},
    )
