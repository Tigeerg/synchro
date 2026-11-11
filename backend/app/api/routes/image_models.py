from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import get_app_settings
from app.core.config import Settings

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


@router.get("", response_model=ImageModelList)
async def list_image_models(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ImageModelList:
    """Catalog of image-capable models, sorted by per-image price (cheapest first).

    Models without a known price sort to the end. Owner-scoping is not needed:
    this is a shared catalog.
    """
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
    return ImageModelList(items=items)
