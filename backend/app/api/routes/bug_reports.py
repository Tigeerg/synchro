from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_app_settings,
    get_current_user,
    get_owner_user,
    get_session,
)
from app.core.config import Settings
from app.models.user import User
from app.schemas.bug_reports import (
    BugReportCreate,
    BugReportList,
    BugReportRead,
    BugReportUpdate,
)
from app.services import bug_reports as service

router = APIRouter(tags=["bug-reports"])


@router.post("/bug-reports", response_model=BugReportRead, status_code=status.HTTP_201_CREATED)
async def post_bug_report(
    payload: BugReportCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> BugReportRead:
    return await service.create_report(session, settings, user, payload)


@router.get("/bug-reports", response_model=BugReportList)
async def get_my_bug_reports(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BugReportList:
    items = await service.list_my_reports(session, user)
    return BugReportList(items=items, total=len(items))


@router.get("/bug-reports/{report_id}", response_model=BugReportRead)
async def get_bug_report(
    report_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BugReportRead:
    return await service.get_visible_report(session, user, report_id)


@router.delete("/bug-reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bug_report(
    report_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    await service.delete_report(session, settings, user, report_id)


@router.post(
    "/bug-reports/{report_id}/files",
    response_model=BugReportRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_bug_report_screenshot(
    report_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> BugReportRead:
    # Bound the read: a huge multipart body must not be loaded fully into memory
    # before the service can reject it by size (P1 review).
    max_upload_bytes = 26 * 1024 * 1024
    data = await file.read(max_upload_bytes + 1)
    if len(data) > max_upload_bytes:
        from app.services.errors import ValidationError

        raise ValidationError("file is too large (max 25 MB)")
    return await service.add_file(
        session, settings, user, report_id, data, file.content_type or "", file.filename or ""
    )


# --- admin (owner) ----------------------------------------------------------


@router.get("/admin/bug-reports/export")
async def export_bug_reports(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    _owner: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    reports = await service.list_all(session, status=status_filter, severity=severity, limit=500)
    data = service.build_export_zip(settings, reports)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="bug-reports.zip"'},
    )


@router.get("/admin/bug-reports", response_model=BugReportList)
async def get_all_bug_reports(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _owner: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> BugReportList:
    items = await service.list_all(session, status=status_filter, severity=severity, limit=limit)
    return BugReportList(items=items, total=len(items))


@router.patch("/admin/bug-reports/{report_id}", response_model=BugReportRead)
async def patch_bug_report(
    report_id: uuid.UUID,
    payload: BugReportUpdate,
    _owner: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> BugReportRead:
    return await service.update_report(session, settings, report_id, payload)
