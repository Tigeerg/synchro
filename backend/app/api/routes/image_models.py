from __future__ import annotations

import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.services.errors import NotFoundError
from app.services.provider_profiles import find_profile

router = APIRouter(prefix="/image-models", tags=["image-models"])


class ImageModelRead(BaseModel):
    id: str
    name: str
    price_rub: float | None


class ImageModelList(BaseModel):
    items: list[ImageModelRead] = Field(default_factory=list)


def _prettify(model_id: str) -> str:
    """Human-friendly display name: 'gpt-image-1' -> 'Gpt Image 1'."""
    value = re.sub(r"[-_]+", " ", model_id).strip()
    if not value:
        return model_id
    return value[:1].upper() + value[1:]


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


def _build_global_catalog(settings: Settings) -> list[ImageModelRead]:
    """Catalog from the global settings.image_models config."""
    items = [
        ImageModelRead(
            id=model_id,
            name=_prettify(model_id),
            price_rub=image_model_price(settings, model_id),
        )
        for model_id in settings.image_models
    ]
    items.sort(
        key=lambda item: (
            item.price_rub is None,  # priced first, then unpriced
            item.price_rub if item.price_rub is not None else float("inf"),
            item.id,
        )
    )
    return items


def _build_profile_catalog(
    settings: Settings, discovered: list[dict] | None
) -> list[ImageModelRead] | None:
    """Image models from a discovered provider snapshot, or None to fall back.

    Each discovered entry with ``category == 'images'`` becomes a catalog row
    whose per-image RUB price is ``price_from`` (with a fallback to the global
    env price table when the model has no price_from).
    """
    if not discovered:
        return None
    items: list[ImageModelRead] = []
    for entry in discovered:
        if not isinstance(entry, dict) or entry.get("category") != "images":
            continue
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        price_from = entry.get("price_from")
        if isinstance(price_from, (int, float)) and not isinstance(price_from, bool):
            price_rub = float(price_from)
        else:
            price_rub = image_model_price(settings, model_id)
        items.append(
            ImageModelRead(
                id=model_id,
                name=_prettify(model_id),
                price_rub=price_rub or None,
            )
        )
    if not items:
        return None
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
    is built from that profile's discovered image models with their real
    per-image RUB prices (BUG-008/009); otherwise (or when the profile has none)
    it falls back to the global ``settings.image_models`` catalog. Models
    without a known price sort to the end.
    """
    if provider_profile_id is not None:
        profile = await find_profile(session, user.id, provider_profile_id)
        if profile is None:
            raise NotFoundError("provider profile not found")
        profile_items = _build_profile_catalog(settings, profile.discovered_models)
        if profile_items is not None:
            return ImageModelList(items=profile_items)

    return ImageModelList(items=_build_global_catalog(settings))
