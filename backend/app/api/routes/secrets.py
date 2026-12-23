from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.models.user import User
from app.services.secret_guard import scan_public

router = APIRouter(prefix="/secrets", tags=["secrets"])


class SecretScanRequest(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)


class SecretScanResponse(BaseModel):
    findings: list[dict[str, Any]]


@router.post("/scan", response_model=SecretScanResponse)
async def scan_message_secrets(
    payload: SecretScanRequest,
    _user: User = Depends(get_current_user),
) -> SecretScanResponse:
    """Return secret span findings without echoing the raw secret value."""
    return SecretScanResponse(findings=scan_public(payload.content))
