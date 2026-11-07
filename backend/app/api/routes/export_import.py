from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.export_import import ImportReport
from app.services.errors import PayloadTooLargeError
from app.services.export_import import build_export_zip, import_archive

router = APIRouter(tags=["export-import"])


def _archive_filename() -> str:
    stamp = date.today().strftime("%Y%m%d")
    return f"synchro-export-{stamp}.synchro"


@router.get("/export")
async def export_account(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> StreamingResponse:
    buffer = await build_export_zip(session, user, settings)

    def iter_bytes():
        yield buffer.getvalue()

    return StreamingResponse(
        iter_bytes(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{_archive_filename()}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/import", response_model=ImportReport)
async def import_account(
    file: UploadFile = File(...),
    mode: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ImportReport:
    data = await file.read()
    if len(data) > settings.import_max_bytes:
        raise PayloadTooLargeError("archive exceeds the import size limit")
    return await import_archive(session, user, settings, data, mode)
