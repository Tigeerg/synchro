from __future__ import annotations

import asyncio
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.services.errors import NotFoundError
from app.services.model_names import prettify_model_id
from app.services.platform_providers import resolve_platform_provider_for_user
from app.services.provider_models import (
    _is_aitunnel,
    fetch_aitunnel_image_prices,
)
from app.services.provider_profiles import find_profile

router = APIRouter(prefix="/image-models", tags=["image-models"])


class ImageModelRead(BaseModel):
    id: str
    name: str
    price_rub: float | None


class ImageModelList(BaseModel):
    items: list[ImageModelRead] = Field(default_factory=list)


def image_model_price(settings: Settings, model_id: str) -> float | None:
    """Per-image RUB price for an image model.

    Convention (see config.py): for image models the FIRST element of
    ai_prices[model] is the RUB price for one generated image (the second
    element is ignored). Absent entry -> None.
    """
    price = settings.ai_prices.get(model_id)
    if not price:
        return None
    try:
        value = float(price[0])
    except (TypeError, ValueError, IndexError):
        return None
    return value or None


def _resolve_image_price(
    settings: Settings,
    model_id: str,
    *,
    discovered_price: float | None = None,
    aitunnel_prices: dict[str, float] | None = None,
) -> float | None:
    """Per-image RUB price for an image model from the richest available source.

    Priority: (1) the profile's discovered ``price_from``, (2) the global env
    price table ``settings.ai_prices``, (3) the best-effort AITunnel public
    catalog (only meaningful when the profile/global base URL is AITunnel).
    Returns None when no source knows a real price.
    """
    if discovered_price is not None:
        return discovered_price
    price = image_model_price(settings, model_id)
    if price is not None:
        return price
    if aitunnel_prices:
        return aitunnel_prices.get(model_id)
    return None


def _build_catalog(
    settings: Settings,
    *,
    discovered: list[dict] | None,
    global_models: list[str],
    aitunnel_prices: dict[str, float] | None = None,
    selected_ids: list[str] | None = None,
) -> list[ImageModelRead] | None:
    """Catalog of image models from the owner's explicit selection.

    ``selected_ids`` (the profile's ``image_models`` selection, Step 2.6.12) is
    authoritative when non-empty. Otherwise the catalog is the global
    ``settings.image_models`` plus (for AITunnel providers) every ``images``-group
    entry of the AITunnel public catalog. Discovered image models are used only to
    price ids that are shown — they are NOT enumerated by themselves, so a
    provider's whole (unselected) image catalog never leaks into the picker.
    Returns None only when there are no candidate models at all.
    """
    discovered_prices: dict[str, float | None] = {}
    for entry in discovered or []:
        if not isinstance(entry, dict) or entry.get("category") != "images":
            continue
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        price_from = entry.get("price_from")
        if isinstance(price_from, (int, float)) and not isinstance(price_from, bool):
            discovered_prices[model_id] = float(price_from)
        else:
            discovered_prices[model_id] = None

    if selected_ids:
        ids: dict[str, None] = {
            model_id: None
            for model_id in selected_ids
            if isinstance(model_id, str) and model_id.strip()
        }
    else:
        ids = {}
        for model_id in global_models:
            if isinstance(model_id, str) and model_id.strip():
                ids[model_id] = None
        # Do NOT enumerate every *discovered* image model here: OpenRouter exposes
        # dozens (recraft/muse/gpt-image/...) that the owner never selected, and
        # they must not appear in the chat's image-model picker. Discovered models
        # only enrich prices for ids shown below; selecting them (profile
        # image_models, `selected_ids`) is what adds them to the catalog.
        if aitunnel_prices:
            ids.update(aitunnel_prices)  # keys enumerate every catalog image model

    if not ids:
        return None

    items = [
        ImageModelRead(
            id=model_id,
            name=prettify_model_id(model_id),
            price_rub=_resolve_image_price(
                settings,
                model_id,
                discovered_price=discovered_prices.get(model_id),
                aitunnel_prices=aitunnel_prices,
            ),
        )
        for model_id in ids
    ]
    items.sort(
        key=lambda item: (
            item.price_rub is None,  # priced first, then unpriced
            item.price_rub if item.price_rub is not None else float("inf"),
            item.id,
        )
    )
    return items


@router.get("", response_model=ImageModelList)
async def list_image_models(
    settings: Annotated[Settings, Depends(get_app_settings)],
    user: Annotated[User, Depends(get_current_user)],
    provider_profile_id: uuid.UUID | None = Query(None),
    session: AsyncSession = Depends(get_session),
) -> ImageModelList:
    """Catalog of image-capable models, sorted by per-image price (cheapest first).

    When ``provider_profile_id`` is given (and owned by the caller) the catalog
    is built from that profile's discovered image models (BUG-008/009); when the
    profile has none, it falls back to the global ``settings.image_models``.

    For AITunnel providers (profiles whose base_url host is AITunnel, or the
    global default base URL when no profile is given) a best-effort, cached
    fetch of the AITunnel public catalog both ENUMERATES every available image
    model and fills in real per-image prices — even when the profile was never
    (re)discovered, so its ``discovered_models`` is empty. Models without a
    known price sort to the end.

    A managed/trial user with an assigned, enabled platform provider and no own
    profile sees that platform key's ``image_models`` so the chat settings
    picker stays consistent with the model actually used for generation.
    """
    profile = None
    if provider_profile_id is not None:
        profile = await find_profile(session, user.id, provider_profile_id)
        if profile is None:
            raise NotFoundError("provider profile not found")
    elif user.default_provider_profile_id is not None:
        # No explicit profile: fall back to the account's default provider so
        # even an older client that calls ``/image-models`` without a param still
        # gets that provider's full image catalog (not just the global defaults).
        profile = await find_profile(session, user.id, user.default_provider_profile_id)

    # A managed/trial user without an own profile is served on the assigned
    # platform key (Step 2.10.2): its ``image_models`` are the catalog.
    platform_provider = None
    if profile is None:
        platform_provider = await resolve_platform_provider_for_user(session, user)

    if profile is not None:
        aitunnel = _is_aitunnel((profile.base_url or "").strip())
    elif platform_provider is not None:
        aitunnel = _is_aitunnel((platform_provider.base_url or "").strip())
    else:
        aitunnel = _is_aitunnel(settings.resolved_ai_base_url)

    aitunnel_prices: dict[str, float] = {}
    if aitunnel:
        # Release the read transaction before best-effort network discovery: a
        # slow/hanging catalog endpoint must not keep a DB connection checked out
        # or stall the picker for tens of seconds.
        await session.commit()
        try:
            aitunnel_prices = await asyncio.wait_for(fetch_aitunnel_image_prices(), timeout=8.0)
        except (TimeoutError, Exception):  # noqa: BLE001 - prices are best-effort
            aitunnel_prices = {}

    if profile is not None:
        if aitunnel:
            # Enumerate the full catalog merged with the profile's discovered
            # image models and the global config.
            catalog = _build_catalog(
                settings,
                discovered=profile.discovered_models,
                global_models=settings.image_models,
                aitunnel_prices=aitunnel_prices,
                selected_ids=profile.image_models,
            )
            return ImageModelList(items=catalog or [])
        # Non-AITunnel profile: discovered image entries only; fall back to the
        # global config when the profile has none.
        catalog = _build_catalog(
            settings,
            discovered=profile.discovered_models,
            global_models=[],
            selected_ids=profile.image_models,
        )
        if catalog is not None:
            return ImageModelList(items=catalog)

    # Platform key (managed/trial, no own profile): the picker offers exactly
    # the key's selected image models (Step 2.6.12, mirroring a profile's
    # ``image_models`` selection), priced from the global table/AITunnel catalog.
    if platform_provider is not None and platform_provider.image_models:
        catalog = _build_catalog(
            settings,
            discovered=None,
            global_models=[],
            aitunnel_prices=aitunnel_prices,
            selected_ids=platform_provider.image_models,
        )
        return ImageModelList(items=catalog or [])

    return ImageModelList(
        items=_build_catalog(
            settings,
            discovered=None,
            global_models=settings.image_models,
            aitunnel_prices=aitunnel_prices,
        )
        or []
    )
