from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session, parse_uuid
from app.core.config import Settings
from app.models.stt_task import SttTask
from app.models.user import User
from app.services.errors import NotFoundError, ValidationError
from app.services.stt_tasks import cleanup_audio, run_bounded

router = APIRouter(prefix="/speech/stt/tasks", tags=["speech"])

logger = logging.getLogger(__name__)


class Segment(BaseModel):
    start_ms: int
    end_ms: int
    text: str


class SttResult(BaseModel):
    text: str
    language: str
    segments: list[Segment]
    fragment_count: int


class SttTaskStatus(BaseModel):
    task_id: uuid.UUID
    status: str
    progress: float | None = None
    error: str | None = None
    result: SttResult | None = None


class SttTaskCreated(BaseModel):
    task_id: uuid.UUID
    status: str


def _get_semaphore(request: Request) -> asyncio.Semaphore:
    semaphore = getattr(request.app.state, "stt_tasks_semaphore", None)
    if semaphore is None:
        semaphore = asyncio.Semaphore(request.app.state.settings.stt_tasks_max_concurrent)
        request.app.state.stt_tasks_semaphore = semaphore
    return semaphore


def _to_status(task: SttTask) -> SttTaskStatus:
    result = None
    if task.result_json:
        result = SttResult(**task.result_json, fragment_count=task.fragment_count or 0)
    return SttTaskStatus(
        task_id=task.id,
        status=task.status,
        progress=1.0 if task.status == "done" else None,
        error=task.error,
        result=result,
    )


def _save_audio(data: bytes) -> str:
    directory = tempfile.mkdtemp(prefix="synchro-stt-")
    path = Path(directory) / "input.pcm"
    path.write_bytes(data)
    return str(path)


async def _read_upload(request: Request, max_bytes: int) -> bytes | None:
    """Read the uploaded audio, returning None when it exceeds ``max_bytes``."""
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        return None
    content_type = request.headers.get("content-type", "") or ""
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            raise ValidationError("uploaded file field 'file' is required")
        data = await upload.read()
        return data if len(data) <= max_bytes else None
    total = 0
    parts: list[bytes] = []
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            return None
        parts.append(chunk)
    return b"".join(parts)


@router.post("", status_code=201, response_model=SttTaskCreated)
async def create_stt_task(
    request: Request,
    sample_rate: int = Query(default=16000, ge=8000, le=48000),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> SttTaskCreated:
    data = await _read_upload(request, settings.stt_tasks_max_bytes)
    if data is None:
        # Rejecting over the limit means a clear `failed` task (per the contract),
        # not a 4xx, so the client can poll one predictable status object.
        task = SttTask(
            user_id=user.id,
            status="failed",
            error="audio exceeds the maximum upload size",
        )
        session.add(task)
        await session.commit()
        return SttTaskCreated(task_id=task.id, status="failed")

    audio_path = _save_audio(data)
    task = SttTask(user_id=user.id, status="pending", audio_path=audio_path)
    session.add(task)
    await session.commit()

    semaphore = _get_semaphore(request)
    asyncio.create_task(
        run_bounded(
            semaphore,
            settings,
            request.app.state.db.session_factory,
            task.id,
            user.id,
            sample_rate,
        )
    )
    return SttTaskCreated(task_id=task.id, status="pending")


@router.get("", response_model=list[SttTaskStatus])
async def list_stt_tasks(
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[SttTaskStatus]:
    result = await session.execute(
        select(SttTask)
        .where(SttTask.user_id == user.id)
        .order_by(SttTask.created_at.desc())
        .limit(limit)
    )
    return [_to_status(task) for task in result.scalars().all()]


@router.get("/{task_id}", response_model=SttTaskStatus)
async def get_stt_task(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SttTaskStatus:
    task = await session.get(SttTask, parse_uuid(task_id, "task"))
    if task is None or task.user_id != user.id:
        raise NotFoundError("task not found")
    return _to_status(task)


@router.delete("/{task_id}", status_code=204)
async def delete_stt_task(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    task = await session.get(SttTask, parse_uuid(task_id, "task"))
    if task is None or task.user_id != user.id:
        raise NotFoundError("task not found")
    audio_path = task.audio_path
    await session.delete(task)
    await session.commit()
    cleanup_audio(audio_path)
    return Response(status_code=204)
