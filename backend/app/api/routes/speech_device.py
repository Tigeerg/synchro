from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.device_speech import (
    DeviceSpeechPolicy,
    DeviceSTTRequest,
    DeviceTTSRequest,
    SpeechDeviceResult,
)
from app.services.device_routing import SpeechDeviceUnavailableError, route_speech
from app.services.stt import recognize
from app.services.stt_usage import record_stt_usage, stt_seconds_from_pcm
from app.services.tts import synthesize_with_type

router = APIRouter(prefix="/speech/device", tags=["speech"])

# Speech capabilities from the frozen catalog (Э7a) whose executor is a local
# PC MCP bridge. The tool name equals the capability id.
_MCP_TOOL = {
    "speech.stt": "speech.stt",
    "speech.tts": "speech.tts",
}
_DEVICE_TIMEOUT_SECONDS = 60


def _route_result(executor: str, **fields) -> SpeechDeviceResult:
    return SpeechDeviceResult(executor=executor, **fields)


async def _cloud_stt(
    settings: Settings,
    payload: DeviceSTTRequest,
    session: AsyncSession,
    user: User,
) -> SpeechDeviceResult:
    if not payload.audio_base64:
        raise SpeechDeviceUnavailableError(
            "no online device and no cloud audio provided for speech.stt"
        )
    try:
        pcm = base64.b64decode(payload.audio_base64)
    except (binascii.Error, ValueError):
        raise SpeechDeviceUnavailableError("audio_base64 is not valid base64") from None
    text = await recognize(settings, pcm, payload.sample_rate)
    await record_stt_usage(
        session, settings, user.id, stt_seconds_from_pcm(pcm, payload.sample_rate)
    )
    return _route_result("cloud", result={"text": text})


async def _cloud_tts(
    settings: Settings, payload: DeviceTTSRequest, user: User
) -> SpeechDeviceResult:
    audio, content_type = await synthesize_with_type(
        settings, payload.text, payload.voice, allow_yandex=user.is_owner
    )
    return _route_result(
        "cloud",
        content_type=content_type,
        audio_base64=base64.b64encode(audio).decode("ascii"),
    )


@router.post("/stt", response_model=SpeechDeviceResult)
async def device_stt(
    payload: DeviceSTTRequest,
    request: Request,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SpeechDeviceResult:
    arguments: dict = {}
    if payload.path is not None:
        arguments["path"] = payload.path
    if payload.language is not None:
        arguments["language"] = payload.language
    if payload.task is not None:
        arguments["task"] = payload.task
    if payload.preprocess is not None:
        arguments["preprocess"] = payload.preprocess

    routed = await route_speech(
        session,
        user,
        request.app.state.agent_connections,
        capability="speech.stt",
        tool=_MCP_TOOL["speech.stt"],
        arguments=arguments,
        requested_device_id=payload.device_id,
        timeout_seconds=_DEVICE_TIMEOUT_SECONDS,
    )
    if routed is not None:
        return SpeechDeviceResult(**routed)
    if payload.policy is DeviceSpeechPolicy.none:
        raise SpeechDeviceUnavailableError("no online device with speech.stt available")
    # prefer_device_then_cloud: fall back to the existing server STT.
    return await _cloud_stt(settings, payload, session, user)


@router.post("/tts", response_model=SpeechDeviceResult)
async def device_tts(
    payload: DeviceTTSRequest,
    request: Request,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SpeechDeviceResult:
    arguments: dict = {"text": payload.text}
    if payload.voice is not None:
        arguments["voice"] = payload.voice
    if payload.out is not None:
        arguments["out"] = payload.out
    if payload.length_scale is not None:
        arguments["length_scale"] = payload.length_scale

    routed = await route_speech(
        session,
        user,
        request.app.state.agent_connections,
        capability="speech.tts",
        tool=_MCP_TOOL["speech.tts"],
        arguments=arguments,
        requested_device_id=payload.device_id,
        timeout_seconds=_DEVICE_TIMEOUT_SECONDS,
    )
    if routed is not None:
        return SpeechDeviceResult(**routed)
    if payload.policy is DeviceSpeechPolicy.none:
        raise SpeechDeviceUnavailableError("no online device with speech.tts available")
    # prefer_device_then_cloud: fall back to the existing server TTS.
    return await _cloud_tts(settings, payload, user)
