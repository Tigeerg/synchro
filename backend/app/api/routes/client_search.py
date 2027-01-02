from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_app_settings, get_current_user
from app.core.config import Settings
from app.models.user import User
from app.services.client_search import client_search_service
from app.services.errors import NotFoundError

router = APIRouter(prefix="/client-search", tags=["client-search"])


class ClientSearchClaimRequest(BaseModel):
    wait_seconds: float = Field(default=1.5, ge=0.0, le=3.0)


class ClientSearchTaskRead(BaseModel):
    id: str
    query: str
    limit: int


class ClientSearchClaimResponse(BaseModel):
    task: ClientSearchTaskRead | None = None


class ClientSearchResultItem(BaseModel):
    title: str = Field(default="", max_length=300)
    url: str = Field(max_length=2000)
    snippet: str = Field(default="", max_length=2000)


class ClientSearchResultRequest(BaseModel):
    results: list[ClientSearchResultItem] = Field(default_factory=list, max_length=20)
    error: str | None = Field(default=None, max_length=500)


class ClientSearchResultResponse(BaseModel):
    accepted: bool


@router.post("/claim", response_model=ClientSearchClaimResponse)
async def claim_client_search(
    request: ClientSearchClaimRequest,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> ClientSearchClaimResponse:
    """Long-poll for a search task queued by the server for this user."""
    if not settings.client_search_enabled:
        return ClientSearchClaimResponse()
    task = await client_search_service.claim(str(user.id), request.wait_seconds)
    return ClientSearchClaimResponse(
        task=ClientSearchTaskRead(**task) if task is not None else None
    )


@router.post("/{request_id}/result", response_model=ClientSearchResultResponse)
async def submit_client_search_result(
    request_id: str,
    payload: ClientSearchResultRequest,
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> ClientSearchResultResponse:
    """Deliver results of a client-side search back to the waiting tool call."""
    if not settings.client_search_enabled:
        return ClientSearchResultResponse(accepted=False)
    accepted = client_search_service.submit(
        str(user.id),
        request_id,
        [item.model_dump() for item in payload.results],
        payload.error,
    )
    if not accepted:
        raise NotFoundError("client search request not found or expired")
    return ClientSearchResultResponse(accepted=True)
