from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.deps import get_app_settings, get_current_user
from app.core.config import Settings
from app.models.user import User
from app.services.tts import list_voices, synthesize_with_type

router = APIRouter(prefix="/speech", tags=["speech"])


class TTSRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None


@router.get("/voices")
async def get_voices(
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> dict:
    return {"items": list_voices(settings)}


@router.post("/tts")
async def post_tts(
    payload: TTSRequest,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> Response:
    audio, content_type = await synthesize_with_type(settings, payload.text, payload.voice)
    suffix = "wav" if content_type == "audio/wav" else "mp3"
    return Response(
        content=audio,
        media_type=content_type,
        headers={"Content-Disposition": f'inline; filename="speech.{suffix}"'},
    )
