from __future__ import annotations

import io
import json
import shutil
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.models.bug_report import BugReport, BugReportFile
from app.models.user import User
from app.schemas.bug_reports import BugReportCreate, BugReportRead, BugReportUpdate
from app.services.anonymize import anonymize
from app.services.errors import NotFoundError, ValidationError

RETENTION_DAYS = 30
_MAX_LOG_BYTES = 1 * 1024 * 1024
_LOG_FILE_LIMIT = 6
_MAX_SCREENSHOTS = 5
_MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024
_SCREENSHOT_MIMES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
# Documents a user may attach alongside screenshots (a saved chat, a report,
# logs in a zip). Stored as-is (no re-encoding); only the extension is taken
# from a fixed whitelist so an arbitrary name can never become a path.
_MAX_DOCUMENTS = 5
_MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
_DOCUMENT_MIMES = {
    "application/pdf": "pdf",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-powerpoint": "ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/rtf": "rtf",
    "text/rtf": "rtf",
    "text/plain": "txt",
    "text/markdown": "md",
    "text/csv": "csv",
    "application/json": "json",
    "application/zip": "zip",
    "application/x-zip-compressed": "zip",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/vnd.oasis.opendocument.spreadsheet": "ods",
    "application/vnd.oasis.opendocument.presentation": "odp",
}
_EXTENSION_MIMES = {ext: mime for mime, ext in _DOCUMENT_MIMES.items()}


def _process_image(data: bytes, content_type: str) -> tuple[bytes, str]:
    """Validate an image, cap its size and re-save it to strip EXIF/metadata."""
    if len(data) > _MAX_SCREENSHOT_BYTES:
        raise ValidationError("screenshot is too large (max 10 MB)")
    if content_type not in _SCREENSHOT_MIMES:
        raise ValidationError("unsupported screenshot type (png/jpeg/webp only)")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001 - Pillow raises several types
        raise ValidationError("screenshot is not a valid image") from exc
    if image.width > 4096 or image.height > 4096:
        image.thumbnail((4096, 4096))
    buffered = io.BytesIO()
    fmt = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}[_SCREENSHOT_MIMES[content_type]]
    if fmt == "JPEG":
        image.convert("RGB").save(buffered, format="JPEG", quality=90)
    elif fmt == "PNG":
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(buffered, format="PNG")
    else:
        image.save(buffered, format="WEBP", quality=90)
    return buffered.getvalue(), _SCREENSHOT_MIMES[content_type]


def _document_extension(filename: str, content_type: str) -> str:
    """Resolve a safe extension for an attached document.

    Prefers the declared MIME type; falls back to a whitelisted extension from
    the original filename (browsers often send ``application/octet-stream`` for
    docx/zip). Never trusts the filename beyond its extension.
    """
    ext = _DOCUMENT_MIMES.get(content_type)
    if ext:
        return ext
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    if suffix in _EXTENSION_MIMES:
        return suffix
    return ""


def _process_document(data: bytes, filename: str, content_type: str) -> tuple[bytes, str, str]:
    """Validate a document attachment and return (data, extension, mime)."""
    if len(data) > _MAX_DOCUMENT_BYTES:
        raise ValidationError("file is too large (max 25 MB)")
    if not data:
        raise ValidationError("file is empty")
    ext = _document_extension(filename, content_type)
    if not ext:
        raise ValidationError("unsupported file type")
    mime = content_type if content_type in _DOCUMENT_MIMES else _EXTENSION_MIMES[ext]
    return data, ext, mime


def _root(settings: Settings) -> Path:
    root = Path(settings.bug_reports_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def report_to_read(report: BugReport) -> BugReportRead:
    return BugReportRead(
        id=report.id,
        public_id=report.public_id,
        title=report.title,
        description=report.description,
        steps=report.steps,
        expected=report.expected,
        actual=report.actual,
        severity=report.severity,
        status=report.status,
        context=report.context,
        created_at=report.created_at,
        updated_at=report.updated_at,
        expires_at=report.expires_at,
    )


async def _next_public_id(session: AsyncSession) -> str:
    year = datetime.now(UTC).year
    prefix = f"BR-{year}-"
    count = (
        await session.scalar(
            select(func.count(BugReport.id)).where(BugReport.public_id.like(f"{prefix}%"))
        )
        or 0
    )
    return f"{prefix}{count + 1:04d}"


def _masked_logs(settings: Settings) -> str:
    """Collect recent server log lines, mask secrets/PII, cap the size."""
    base = Path(settings.diagnostics_dir)
    if not base.exists():
        return ""
    files: list[Path] = []
    for path in base.rglob("*"):
        if path.is_file():
            try:
                files.append(path)
            except OSError:
                continue
    files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    chunks: list[str] = []
    total = 0
    for path in files[:_LOG_FILE_LIMIT]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        masked, _ = anonymize(text)
        chunks.append(f"### {path.name}\n{masked}")
        total += len(masked)
        if total >= _MAX_LOG_BYTES:
            break
    combined = "\n\n".join(chunks)
    return combined[:_MAX_LOG_BYTES]


def _build_report_markdown(report: BugReport, logs_attached: bool) -> str:
    lines = [
        f"# {report.public_id} — {report.title}",
        "",
        f"- **Статус:** {report.status}",
        f"- **Важность:** {report.severity or 'не указана'}",
        f"- **Создано:** {report.created_at.isoformat()}",
        f"- **Автор (user_id):** {report.user_id}",
        "",
        "## Что случилось",
        report.description.strip(),
        "",
    ]
    if report.steps:
        lines += ["## Шаги воспроизведения", report.steps.strip(), ""]
    if report.expected:
        lines += ["## Ожидалось", report.expected.strip(), ""]
    if report.actual:
        lines += ["## Получилось", report.actual.strip(), ""]
    if report.context:
        lines += [
            "## Контекст (кратко)",
            "```json",
            json.dumps(report.context, ensure_ascii=False, indent=2)[:20_000],
            "```",
            "",
        ]
    if logs_attached:
        lines += ["## Логи", "Приложены в `logs.txt` (замаскированы).", ""]
    return "\n".join(lines)


def _write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


async def create_report(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: BugReportCreate,
) -> BugReportRead:
    now = datetime.now(UTC)
    report: BugReport | None = None
    public_id = ""
    # `public_id` is derived from a count; a concurrent create can take the same
    # number. Retry on the unique violation instead of returning a 500.
    for _ in range(5):
        public_id = await _next_public_id(session)
        candidate = BugReport(
            public_id=public_id,
            user_id=user.id,
            title=payload.title.strip(),
            description=payload.description.strip(),
            steps=(payload.steps or "").strip() or None,
            expected=(payload.expected or "").strip() or None,
            actual=(payload.actual or "").strip() or None,
            severity=payload.severity,
            status="new",
            context=payload.context,
            expires_at=now + timedelta(days=RETENTION_DAYS),
        )
        session.add(candidate)
        try:
            await session.flush()
            report = candidate
            break
        except IntegrityError:
            await session.rollback()
    if report is None:
        raise ValidationError("could not allocate a bug report id; try again")

    directory = _root(settings) / public_id
    files: list[BugReportFile] = []

    context_payload = payload.context or {}
    context_bytes = json.dumps(context_payload, ensure_ascii=False, indent=2).encode("utf-8")
    await run_in_threadpool(_write_file, directory / "context.json", context_bytes)
    files.append(
        BugReportFile(
            report_id=report.id,
            user_id=user.id,
            kind="context",
            path=f"{public_id}/context.json",
            mime="application/json",
            size_bytes=len(context_bytes),
        )
    )

    logs_text = await run_in_threadpool(_masked_logs, settings) if payload.include_logs else ""
    if logs_text:
        logs_bytes = logs_text.encode("utf-8")
        await run_in_threadpool(_write_file, directory / "logs.txt", logs_bytes)
        files.append(
            BugReportFile(
                report_id=report.id,
                user_id=user.id,
                kind="log",
                path=f"{public_id}/logs.txt",
                mime="text/plain",
                size_bytes=len(logs_bytes),
            )
        )

    markdown = _build_report_markdown(report, bool(logs_text))
    markdown_bytes = markdown.encode("utf-8")
    await run_in_threadpool(_write_file, directory / "report.md", markdown_bytes)
    files.append(
        BugReportFile(
            report_id=report.id,
            user_id=user.id,
            kind="report",
            path=f"{public_id}/report.md",
            mime="text/markdown",
            size_bytes=len(markdown_bytes),
        )
    )

    session.add_all(files)
    await session.commit()
    await session.refresh(report)
    return report_to_read(report)


async def add_file(
    session: AsyncSession,
    settings: Settings,
    user: User,
    report_id,
    data: bytes,
    content_type: str,
    filename: str = "",
) -> BugReportRead:
    """Attach a screenshot (image) or a document to a bug report.

    Images are validated and re-saved to strip EXIF; documents are stored as-is
    with a whitelisted extension. A company can attach a saved chat/report
    (.docx/.pdf/...) instead of only screenshots (BR-2026-0001).
    """
    row = await _get_report(session, report_id)
    if row.user_id != user.id and not user.is_owner:
        raise NotFoundError("bug report not found")
    is_image = content_type in _SCREENSHOT_MIMES
    if is_image:
        count = (
            await session.scalar(
                select(func.count(BugReportFile.id)).where(
                    BugReportFile.report_id == row.id, BugReportFile.kind == "screenshot"
                )
            )
            or 0
        )
        if count >= _MAX_SCREENSHOTS:
            raise ValidationError("too many screenshots (max 5)")
        processed, ext = await run_in_threadpool(_process_image, data, content_type)
        name = f"{uuid.uuid4().hex}.{ext}"
        await run_in_threadpool(
            _write_file, _root(settings) / row.public_id / "screenshots" / name, processed
        )
        session.add(
            BugReportFile(
                report_id=row.id,
                user_id=user.id,
                kind="screenshot",
                path=f"{row.public_id}/screenshots/{name}",
                mime=content_type,
                size_bytes=len(processed),
            )
        )
    else:
        count = (
            await session.scalar(
                select(func.count(BugReportFile.id)).where(
                    BugReportFile.report_id == row.id, BugReportFile.kind == "file"
                )
            )
            or 0
        )
        if count >= _MAX_DOCUMENTS:
            raise ValidationError("too many files (max 5)")
        processed, ext, mime = await run_in_threadpool(
            _process_document, data, filename, content_type
        )
        name = f"{uuid.uuid4().hex}.{ext}"
        await run_in_threadpool(
            _write_file, _root(settings) / row.public_id / "files" / name, processed
        )
        session.add(
            BugReportFile(
                report_id=row.id,
                user_id=user.id,
                kind="file",
                path=f"{row.public_id}/files/{name}",
                mime=mime,
                size_bytes=len(processed),
            )
        )
    await session.commit()
    await session.refresh(row)
    return report_to_read(row)


async def list_my_reports(session: AsyncSession, user: User) -> list[BugReportRead]:
    rows = await session.scalars(
        select(BugReport).where(BugReport.user_id == user.id).order_by(BugReport.created_at.desc())
    )
    return [report_to_read(row) for row in rows]


async def _get_report(session: AsyncSession, report_id) -> BugReport:
    row = await session.get(BugReport, report_id)
    if row is None:
        raise NotFoundError("bug report not found")
    return row


async def get_visible_report(session: AsyncSession, user: User, report_id) -> BugReportRead:
    row = await _get_report(session, report_id)
    if row.user_id != user.id and not user.is_owner:
        raise NotFoundError("bug report not found")
    return report_to_read(row)


async def delete_report(session: AsyncSession, settings: Settings, user: User, report_id) -> None:
    row = await _get_report(session, report_id)
    if row.user_id != user.id and not user.is_owner:
        raise NotFoundError("bug report not found")
    directory = _root(settings) / row.public_id
    await session.delete(row)
    await session.commit()
    shutil.rmtree(directory, ignore_errors=True)


async def list_all(
    session: AsyncSession,
    *,
    status: str | None = None,
    severity: str | None = None,
    limit: int = 100,
) -> list[BugReportRead]:
    conditions = []
    if status:
        conditions.append(BugReport.status == status)
    if severity:
        conditions.append(BugReport.severity == severity)
    rows = await session.scalars(
        select(BugReport)
        .where(*conditions)
        .order_by(BugReport.created_at.desc())
        .limit(max(1, min(limit, 500)))
    )
    return [report_to_read(row) for row in rows]


async def update_report(
    session: AsyncSession, settings: Settings, report_id, payload: BugReportUpdate
) -> BugReportRead:
    row = await _get_report(session, report_id)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(row, field, value)
    await session.commit()
    await session.refresh(row)
    # Keep the on-disk Markdown in sync with the status/severity.
    directory = _root(settings) / row.public_id
    if (directory / "logs.txt").exists():
        logs_attached = True
    else:
        logs_attached = False
    _write_file(directory / "report.md", _build_report_markdown(row, logs_attached).encode("utf-8"))
    return report_to_read(row)


def build_export_zip(settings: Settings, reports: list[BugReportRead]) -> bytes:
    root = _root(settings)
    buffer = io.BytesIO()
    manifest: list[dict] = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for report in reports:
            directory = root / report.public_id
            if directory.exists():
                for path in directory.rglob("*"):
                    if path.is_file():
                        archive.write(path, path.relative_to(root))
            manifest.append(
                {
                    "public_id": report.public_id,
                    "title": report.title,
                    "status": report.status,
                    "severity": report.severity,
                    "created_at": report.created_at.isoformat(),
                }
            )
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buffer.getvalue()


async def cleanup_expired(session: AsyncSession, settings: Settings) -> int:
    now = datetime.now(UTC)
    rows = await session.scalars(
        select(BugReport).where(BugReport.expires_at.is_not(None), BugReport.expires_at < now)
    )
    expired = list(rows)
    for row in expired:
        directory = _root(settings) / row.public_id
        shutil.rmtree(directory, ignore_errors=True)
        await session.delete(row)
    if expired:
        await session.commit()
    return len(expired)
