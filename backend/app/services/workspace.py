from __future__ import annotations

import hashlib
import logging
import os
import uuid
from pathlib import Path

from anyio import to_thread
from sqlalchemy import func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.workspace import WorkspaceFileList, WorkspaceFileRead, WorkspaceLimits
from app.services.document_extract import is_extractable
from app.services.errors import ConflictError, NotFoundError, PayloadTooLargeError, ValidationError
from app.services.projects import get_owned_project

logger = logging.getLogger(__name__)

# Folders are implicit (a path segment), so an empty folder has no row of its
# own. A tiny hidden marker row ``.keep`` represents it and is filtered from
# every listing. The same marker is used by the chat files panel.
FOLDER_MARKER = ".keep"

# The stored `path` column is String(500); the whole final path (including a
# chat prefix) must fit, so every write checks it before changing rows.
MAX_PATH_LENGTH = 500


def path_starts_with(value: str):
    """Literal "path begins with value" condition (BUG-033).

    ``Column.startswith()`` compiles to ``LIKE value || '%'`` where ``_`` and
    ``%`` inside ``value`` are wildcards, so deleting ``report_2026`` used to hit
    ``reportX2026`` too. A ``substr`` comparison has no pattern semantics and
    works on both SQLite and PostgreSQL.
    """
    if not value:
        return true()
    return func.substr(WorkspaceFile.path, 1, len(value)) == value


def _ancestor_paths(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    return ["/".join(parts[:index]) for index in range(1, len(parts) + 1)]


async def _file_path_taken(
    session: AsyncSession,
    project_id: uuid.UUID,
    path: str,
    ignore_id: uuid.UUID | None = None,
) -> bool:
    stmt = select(WorkspaceFile.id).where(
        WorkspaceFile.project_id == project_id,
        WorkspaceFile.path == path,
    )
    if ignore_id is not None:
        stmt = stmt.where(WorkspaceFile.id != ignore_id)
    return await session.scalar(stmt) is not None


async def _folder_path_taken(session: AsyncSession, project_id: uuid.UUID, path: str) -> bool:
    """True when ``path`` is an existing folder (some row lives under it)."""
    row = await session.scalar(
        select(WorkspaceFile.id).where(
            WorkspaceFile.project_id == project_id,
            path_starts_with(f"{path}/"),
        )
    )
    return row is not None


async def _assert_ancestors_not_files(
    session: AsyncSession,
    project_id: uuid.UUID,
    path: str,
    ignore_id: uuid.UUID | None = None,
) -> None:
    """Every ancestor segment must be a folder, not a file with that name."""
    ancestors = _ancestor_paths(path)
    if not ancestors:
        return
    stmt = select(WorkspaceFile.path).where(
        WorkspaceFile.project_id == project_id,
        WorkspaceFile.path.in_(ancestors),
    )
    if ignore_id is not None:
        stmt = stmt.where(WorkspaceFile.id != ignore_id)
    clash = await session.scalar(stmt)
    if clash is not None:
        raise ConflictError("a file already uses this name")


async def _assert_new_file_path(
    session: AsyncSession,
    project_id: uuid.UUID,
    path: str,
    ignore_id: uuid.UUID | None = None,
) -> None:
    """A path may be a file or a folder, never both, and must fit the limit."""
    if len(path) > MAX_PATH_LENGTH:
        raise ValidationError("path is too long")
    if await _file_path_taken(session, project_id, path, ignore_id):
        raise ConflictError("a file with this path already exists")
    if await _folder_path_taken(session, project_id, path):
        raise ConflictError("a folder with this name already exists")
    await _assert_ancestors_not_files(session, project_id, path, ignore_id)


def workspace_to_read(file_row: WorkspaceFile) -> WorkspaceFileRead:
    return WorkspaceFileRead(
        id=file_row.id,
        path=file_row.path,
        name=file_row.name,
        mime=file_row.mime,
        size_bytes=file_row.size_bytes,
        # Internal "extracting" shows as "pending" to the client (BUG-019).
        extract_status=(
            "pending" if file_row.extract_status == "extracting" else file_row.extract_status
        ),
        extract_error=file_row.extract_error,
        created_at=file_row.created_at,
        updated_at=file_row.updated_at,
    )


def _clean_filename(filename: str) -> str:
    """Strip the client-provided name to a single safe path segment."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not base:
        raise ValidationError("empty filename")
    base = base.replace("/", "").replace("\\", "")
    if base in (".", ".."):
        raise ValidationError("invalid filename")
    if len(base) > 255:
        raise ValidationError("filename too long")
    if any(ord(ch) < 32 for ch in base):
        raise ValidationError("invalid filename: control character")
    return base


def normalize_path(folder: str | None, filename: str) -> tuple[str, str]:
    """Build the logical project path and validate every segment."""
    name = _clean_filename(filename)
    segments = [name]
    if folder and folder.strip():
        parts = [part for part in folder.replace("\\", "/").split("/") if part]
        # Splitting on "/" drops empty pieces; re-check by explicit walk so that
        # an empty or '.'/'..' segment anywhere is rejected, including leading
        # separator (absolute path) and double slashes.
        raw_parts = folder.replace("\\", "/").split("/")
        for part in raw_parts:
            if not part:
                raise ValidationError("invalid path: empty segment")
            if part in (".", ".."):
                raise ValidationError("invalid path: '.' or '..' not allowed")
        segments = parts + [name]
    path = "/".join(segments)
    if len(path) > 500:
        raise ValidationError("path too long")
    return path, segments[-1]


def _project_dir(settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID) -> Path:
    return Path(settings.workspace_dir) / str(user_id) / str(project_id)


def _file_path(
    settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID, file_id: uuid.UUID
) -> Path:
    return _project_dir(settings, user_id, project_id) / str(file_id)


_STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def _open_tmp(tmp_path: Path):
    """Create the storage dir and open a temp file for streaming writes."""
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    return open(tmp_path, "wb")


def _write_chunk(handle, chunk: bytes) -> None:
    handle.write(chunk)


def _close_and_unlink(handle, tmp_path: Path) -> None:
    """Close an open handle and remove the temp file (Windows-safe order)."""
    try:
        handle.close()
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "workspace_tmp_cleanup_failed", extra={"path": str(tmp_path), "error": str(exc)}
            )


def _finalize(tmp_path: Path, dest: Path) -> None:
    os.replace(tmp_path, dest)


def _remove_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        # Missing or unreadable underlying storage must not 500 the API; the
        # DB row is already gone, so the client-visible state is consistent.
        logger.warning("workspace_remove_failed", extra={"path": str(path), "error": str(exc)})


async def list_files(
    session: AsyncSession, user: User, settings: Settings, project_id: uuid.UUID
) -> WorkspaceFileList:
    await get_owned_project(session, user, project_id)
    all_rows = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user.id,
            )
            .order_by(WorkspaceFile.sort_order, WorkspaceFile.path)
        )
    )
    rows = [row for row in all_rows if row.name != FOLDER_MARKER]
    folders: set[str] = set()
    for row in all_rows:
        parts = row.path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            folders.add("/".join(parts[:index]))
    used = sum(row.size_bytes for row in rows)
    return WorkspaceFileList(
        items=[workspace_to_read(row) for row in rows],
        total=len(rows),
        used_bytes=used,
        limits=WorkspaceLimits(
            max_file_bytes=settings.workspace_max_file_bytes,
            max_project_bytes=settings.workspace_max_project_bytes,
            max_files=settings.workspace_max_files_per_project,
        ),
        folders=sorted(folders),
    )


async def create_file(
    session: AsyncSession,
    user: User,
    project: Project,
    settings: Settings,
    upload_stream,
    filename: str,
    content_type: str | None,
    folder: str | None,
) -> WorkspaceFile:
    path, name = normalize_path(folder, filename)
    # BUG-034: a file must not take a folder's path, sit inside a file, or
    # exceed the stored limit — checked before any bytes hit the disk.
    await _assert_new_file_path(session, project.id, path)

    file_count = (
        await session.scalar(
            select(func.count(WorkspaceFile.id)).where(WorkspaceFile.project_id == project.id)
        )
        or 0
    )
    if file_count >= settings.workspace_max_files_per_project:
        raise PayloadTooLargeError("project file limit reached")

    file_id = uuid.uuid4()
    storage_key = f"{user.id}/{project.id}/{file_id}"
    disk_path = _file_path(settings, user.id, project.id, file_id)
    tmp_path = disk_path.with_name(f"{disk_path.name}.tmp")

    digest = hashlib.sha256()
    size = 0
    handle = None
    replaced = False
    try:
        handle = await to_thread.run_sync(_open_tmp, tmp_path)
        while True:
            chunk = await upload_stream.read(_STREAM_CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
            if size > settings.workspace_max_file_bytes:
                # Abort as soon as the limit is exceeded: do not keep draining
                # the rest of the upload into memory or disk.
                raise PayloadTooLargeError("file exceeds the per-file size limit")
            await to_thread.run_sync(_write_chunk, handle, chunk)
        if size == 0:
            raise ValidationError("empty file is not allowed")
        await to_thread.run_sync(handle.close)
        handle = None
        await to_thread.run_sync(_finalize, tmp_path, disk_path)
        replaced = True
    finally:
        if handle is not None:
            await to_thread.run_sync(_close_and_unlink, handle, tmp_path)
        elif not replaced:
            await to_thread.run_sync(_remove_file, tmp_path)

    used = (
        await session.scalar(
            select(func.coalesce(func.sum(WorkspaceFile.size_bytes), 0)).where(
                WorkspaceFile.project_id == project.id
            )
        )
        or 0
    )
    if used + size > settings.workspace_max_project_bytes:
        await to_thread.run_sync(_remove_file, disk_path)
        raise PayloadTooLargeError("upload would exceed the project size limit")

    row = WorkspaceFile(
        id=file_id,
        user_id=user.id,
        project_id=project.id,
        path=path,
        name=name,
        mime=content_type or "application/octet-stream",
        size_bytes=size,
        sha256=digest.hexdigest(),
        storage_key=storage_key,
        # Unsupported formats are stored for download but can never produce
        # text; mark them instead of leaving them "pending" forever.
        extract_status="pending" if is_extractable(name) else "unsupported",
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        await to_thread.run_sync(_remove_file, disk_path)
        raise ConflictError("a file with this path already exists in the project") from exc
    await session.refresh(row)
    return row


async def get_owned_file(
    session: AsyncSession, user: User, project_id: uuid.UUID, file_id: uuid.UUID
) -> WorkspaceFile:
    await get_owned_project(session, user, project_id)
    row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.project_id == project_id,
            WorkspaceFile.user_id == user.id,
        )
    )
    if row is None:
        raise NotFoundError("file not found")
    return row


def resolve_file_path(settings: Settings, row: WorkspaceFile) -> Path:
    return _file_path(settings, row.user_id, row.project_id, row.id)


async def delete_file(
    session: AsyncSession, user: User, settings: Settings, project_id: uuid.UUID, file_id: uuid.UUID
) -> None:
    row = await get_owned_file(session, user, project_id, file_id)
    disk_path = _file_path(settings, user.id, project_id, file_id)
    # Explicit cleanup (SQLite FK cascade may be off in some setups); FK also
    # has ON DELETE CASCADE for PostgreSQL.
    from app.services.doc_chunks import delete_file_chunks

    await delete_file_chunks(session, file_id)
    await session.delete(row)
    await session.commit()
    await to_thread.run_sync(_remove_file, disk_path)


# --- folders and move/rename (shared by the project page and the chat panel) --


def normalize_folder_value(value: str | None, *, required: bool = False) -> str:
    """Validate a folder path relative to the storage prefix.

    Rejects absolute paths, empty / ``.`` / ``..`` segments and over-long paths.
    Returns ``""`` for the root unless ``required`` is set.
    """
    raw = (value or "").strip().replace("\\", "/")
    if not raw:
        if required:
            raise ValidationError("folder is required")
        return ""
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValidationError("invalid folder")
    cleaned = "/".join(parts)
    if len(cleaned) > 500:
        raise ValidationError("folder path is too long")
    return cleaned


async def _folder_has_any_row(
    session: AsyncSession, project_id: uuid.UUID, prefix: str, folder: str
) -> bool:
    """Backward-compatible wrapper; the check itself lives in one place."""
    return await _folder_path_taken(session, project_id, f"{prefix}{folder}")


async def create_folder(
    session: AsyncSession,
    user: User,
    project: Project,
    settings: Settings,
    folder: str | None,
    prefix: str = "",
) -> WorkspaceFile:
    """Create an empty folder via a hidden ``.keep`` marker row."""
    from app.services.file_versions import _BytesStream

    cleaned = normalize_folder_value(folder, required=True)
    full_path = f"{prefix}{cleaned}"
    if len(full_path) > MAX_PATH_LENGTH:
        raise ValidationError("path is too long")
    if await _folder_has_any_row(session, project.id, prefix, cleaned):
        raise ConflictError("this folder already exists")
    # A file with exactly this path, or an ancestor that is a file, would make
    # the tree ambiguous (BUG-034).
    if await _file_path_taken(session, project.id, full_path):
        raise ConflictError("a file with this name already exists")
    await _assert_ancestors_not_files(session, project.id, full_path)
    return await create_file(
        session,
        user,
        project,
        settings,
        _BytesStream(b" "),
        FOLDER_MARKER,
        "text/plain",
        f"{prefix}{cleaned}",
    )


async def move_workspace_file(
    session: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    file_id: uuid.UUID,
    *,
    folder: str | None = None,
    name: str | None = None,
    prefix: str = "",
) -> WorkspaceFile:
    """Move and/or rename one file by changing its path only.

    The row keeps its id, so chat/project attachments that point at it stay
    valid. ``folder=None`` keeps the current folder; ``folder=""`` moves to the
    root. A path collision is reported instead of overwriting silently.
    """
    row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.project_id == project_id,
            WorkspaceFile.user_id == user.id,
        )
    )
    if row is None or row.name == FOLDER_MARKER:
        raise NotFoundError("file not found")

    if folder is None:
        relative = row.path[len(prefix) :] if prefix and row.path.startswith(prefix) else row.path
        target_folder = "/".join(relative.split("/")[:-1])
    else:
        target_folder = normalize_folder_value(folder)

    target_name = row.name
    if name is not None:
        target_name = _clean_filename(name)
        if target_name == FOLDER_MARKER:
            raise ValidationError("this file name is reserved")

    rel_path, cleaned_name = normalize_path(target_folder or None, target_name)
    new_path = f"{prefix}{rel_path}"
    if new_path != row.path:
        await _assert_new_file_path(session, project_id, new_path, ignore_id=row.id)
        row.path = new_path
    row.name = cleaned_name
    try:
        await session.commit()
    except IntegrityError as exc:
        # A concurrent request took the destination between our check and the
        # commit: report a conflict instead of a 500 (BUG-034).
        await session.rollback()
        raise ConflictError("a file with this path already exists") from exc
    await session.refresh(row)
    return row


async def rename_workspace_folder(
    session: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    old: str | None,
    new: str | None,
    prefix: str = "",
) -> int:
    """Rename/move a folder and every file inside it (paths change, ids stay).

    Rejects moving a folder into itself or one of its subfolders and reports a
    destination collision instead of silently merging two folders.
    """
    old_clean = normalize_folder_value(old, required=True)
    new_clean = normalize_folder_value(new, required=True)
    if old_clean == new_clean:
        return 0
    if new_clean == old_clean or new_clean.startswith(f"{old_clean}/"):
        raise ValidationError("cannot move a folder into itself")

    old_base = f"{prefix}{old_clean}/"
    new_base = f"{prefix}{new_clean}/"
    rows = list(
        await session.scalars(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user.id,
                path_starts_with(old_base),
            )
        )
    )
    if not rows:
        raise NotFoundError("folder not found")

    # The whole renamed subtree must still fit the stored limit.
    too_long = [
        row for row in rows if len(f"{new_base}{row.path[len(old_base) :]}") > MAX_PATH_LENGTH
    ]
    if too_long:
        raise ValidationError("path is too long")

    if await _folder_path_taken(session, project_id, f"{prefix}{new_clean}"):
        raise ConflictError("a folder with this name already exists")
    if await _file_path_taken(session, project_id, f"{prefix}{new_clean}"):
        raise ConflictError("a file with this name already exists")
    await _assert_ancestors_not_files(session, project_id, f"{prefix}{new_clean}")

    for row in rows:
        row.path = f"{new_base}{row.path[len(old_base) :]}"
    try:
        await session.commit()
    except IntegrityError as exc:
        # Two renames onto the same name: the unique (project_id, path) index is
        # the last line of defence; answer with a conflict, not a 500 (BUG-034).
        await session.rollback()
        raise ConflictError("a folder with this name already exists") from exc
    return len(rows)


async def delete_workspace_folder(
    session: AsyncSession,
    user: User,
    settings: Settings,
    project_id: uuid.UUID,
    folder: str | None,
    prefix: str = "",
) -> int:
    """Delete a folder and every row under it (explicit; the UI warns first)."""
    cleaned = normalize_folder_value(folder, required=True)
    base = f"{prefix}{cleaned}/"
    rows = list(
        await session.scalars(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user.id,
                path_starts_with(base),
            )
        )
    )
    if not rows:
        raise NotFoundError("folder not found")
    file_ids = [row.id for row in rows]
    user_files = sum(1 for row in rows if row.name != FOLDER_MARKER)
    for row in rows:
        await session.delete(row)
    await session.commit()
    for file_id in file_ids:
        await to_thread.run_sync(_remove_file, _file_path(settings, user.id, project_id, file_id))
    return user_files


async def purge_project_dir(settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID) -> None:
    """Remove the whole project directory from disk (best-effort)."""

    def _purge(path: Path) -> None:
        try:
            if path.exists():
                for child in path.iterdir():
                    if child.is_file():
                        child.unlink(missing_ok=True)
                path.rmdir()
        except OSError as exc:
            logger.warning("workspace_purge_partial", extra={"path": str(path), "error": str(exc)})

    await to_thread.run_sync(_purge, _project_dir(settings, user_id, project_id))
