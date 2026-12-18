from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.file_version import WorkspaceFileVersion
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.errors import ConflictError, NotFoundError
from app.services.workspace import create_file, resolve_file_path

# How many versions to keep per conversation (bounded so history cannot grow
# without limit on a busy chat).
MAX_VERSIONS_PER_CONVERSATION = 30


class _BytesStream:
    """In-memory async-readable stream so create_file's ``await read()`` works."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._data):
            return b""
        if size is None or size < 0:
            chunk = self._data[self._offset :]
        else:
            chunk = self._data[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk


def _version_dir(settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID) -> Path:
    return Path(settings.workspace_dir) / "_versions" / str(user_id) / str(project_id)


def _version_path(
    settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID, version_id: uuid.UUID
) -> Path:
    return _version_dir(settings, user_id, project_id) / str(version_id)


async def snapshot_file(
    session: AsyncSession,
    settings: Settings,
    file_row: WorkspaceFile,
    *,
    conversation_id: uuid.UUID | None = None,
    reason: str = "regenerated",
) -> WorkspaceFileVersion | None:
    """Copy a file's bytes into version storage and record a version row.

    Best-effort: returns ``None`` (and never raises) if the bytes cannot be read,
    so a regeneration is never blocked by checkpointing.
    """
    version_id = uuid.uuid4()
    try:
        source = resolve_file_path(settings, file_row)
        target = _version_path(settings, file_row.user_id, file_row.project_id, version_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    except OSError:
        return None

    version = WorkspaceFileVersion(
        id=version_id,
        user_id=file_row.user_id,
        project_id=file_row.project_id,
        conversation_id=conversation_id,
        file_id=file_row.id,
        path=file_row.path,
        name=file_row.name,
        mime=file_row.mime,
        size_bytes=file_row.size_bytes,
        sha256=file_row.sha256,
        storage_key=f"_versions/{file_row.user_id}/{file_row.project_id}/{version_id}",
        reason=reason,
    )
    session.add(version)
    await session.flush()
    await _trim_history(session, settings, version)
    return version


async def _trim_history(
    session: AsyncSession, settings: Settings, version: WorkspaceFileVersion
) -> None:
    """Keep only the most recent versions for a conversation."""
    if version.conversation_id is None:
        return
    rows = (
        await session.scalars(
            select(WorkspaceFileVersion)
            .where(WorkspaceFileVersion.conversation_id == version.conversation_id)
            .order_by(WorkspaceFileVersion.created_at.desc())
        )
    ).all()
    for stale in rows[MAX_VERSIONS_PER_CONVERSATION:]:
        path = _version_path(settings, stale.user_id, stale.project_id, stale.id)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        await session.delete(stale)


async def list_versions(
    session: AsyncSession, user: User, conversation_id: uuid.UUID
) -> list[WorkspaceFileVersion]:
    rows = await session.scalars(
        select(WorkspaceFileVersion)
        .where(
            WorkspaceFileVersion.conversation_id == conversation_id,
            WorkspaceFileVersion.user_id == user.id,
        )
        .order_by(WorkspaceFileVersion.created_at.desc())
    )
    return list(rows)


async def get_owned_version(
    session: AsyncSession, user: User, conversation_id: uuid.UUID, version_id: uuid.UUID
) -> WorkspaceFileVersion:
    row = await session.scalar(
        select(WorkspaceFileVersion).where(
            WorkspaceFileVersion.id == version_id,
            WorkspaceFileVersion.conversation_id == conversation_id,
            WorkspaceFileVersion.user_id == user.id,
        )
    )
    if row is None:
        raise NotFoundError("version not found")
    return row


async def restore_version(
    session: AsyncSession,
    settings: Settings,
    user: User,
    project: Project,
    version: WorkspaceFileVersion,
) -> WorkspaceFile:
    """Recreate a workspace file from a version snapshot (unique name on conflict)."""
    path = _version_path(settings, version.user_id, version.project_id, version.id)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise NotFoundError("version content is missing") from exc

    for attempt in range(20):
        candidate = version.name if attempt == 0 else _suffixed(version.name, attempt)
        try:
            return await create_file(
                session,
                user,
                project,
                settings,
                _BytesStream(data),
                candidate,
                version.mime,
                None,
                dedupe=False,
            )
        except ConflictError:
            continue  # name taken: retry with a numeric suffix
        except Exception as exc:  # noqa: BLE001 - surface size/validation errors as-is
            raise exc
    raise NotFoundError("could not restore version: name is taken")


def _suffixed(name: str, attempt: int) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        return f"{name} ({attempt + 1})"
    return f"{stem} ({attempt + 1}).{ext}"
