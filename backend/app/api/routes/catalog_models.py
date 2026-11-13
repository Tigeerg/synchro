from __future__ import annotations

import re
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.services.errors import NotFoundError
from app.services.platform_providers import resolve_platform_provider_for_user
from app.services.provider_models import (
    _is_aitunnel,
    _price,
    _range,
    fetch_aitunnel_catalog_index,
)
from app.services.provider_profiles import find_profile

router = APIRouter(prefix="/catalog-models", tags=["catalog-models"])

# Category -> AITunnel public-catalog group name (Step 2.6.11 §Каталог по категории).
CatalogCategory = Literal["text", "images", "videos", "transcriptions", "speech"]
CATEGORY_GROUP: dict[str, str] = {
    "text": "chat",
    "images": "images",
    "videos": "videos",
    "transcriptions": "transcriptions",
    "speech": "speech",
}


class CatalogModelRead(BaseModel):
    id: str
    name: str
    category: str
    price_unit: str | None = None
    price_from: float | None = None
    price_to: float | None = None
    vision: bool = False
    # Accepted inputs / produced outputs (Step 1.5): e.g. ["text","image"] -> ["text"].
    inputs: list[str] = Field(default_factory=lambda: ["text"])
    outputs: list[str] = Field(default_factory=lambda: ["text"])


class CatalogModelList(BaseModel):
    category: str
    items: list[CatalogModelRead] = Field(default_factory=list)


def _prettify(model_id: str) -> str:
    """Human-friendly display name: 'gpt-image-1' -> 'Gpt Image 1'."""
    value = re.sub(r"[-_]+", " ", model_id).strip()
    if not value:
        return model_id
    return value[:1].upper() + value[1:]


def _catalog_vision(entry: dict) -> bool:
    """Whether a catalog entry hints an image input (vision) for a chat model.

    AITunnel chat entries expose ``modalities`` as a dict
    ``{"input": ["text", "image", ...], "output": [...]}``; older payloads may
    use a flat ``input_modalities`` list/string.
    """
    modalities = entry.get("modalities")
    if isinstance(modalities, dict):
        inputs = modalities.get("input")
        if isinstance(inputs, list) and any(
            isinstance(item, str) and item.lower() == "image" for item in inputs
        ):
            return True
        if isinstance(inputs, str) and "image" in inputs.lower():
            return True
    for key in ("input_modalities", "modalities"):
        value = entry.get(key)
        if isinstance(value, list) and any(
            isinstance(item, str) and item.lower() == "image" for item in value
        ):
            return True
        if isinstance(value, str) and "image" in value.lower():
            return True
    return False


def _build_item(
    model_id: str,
    category: str,
    *,
    discovered_entry: dict | None,
    catalog_entry: dict | None,
) -> CatalogModelRead:
    """Assemble a catalog item, taking per-category prices from the catalog entry.

    Prices (Step 2.6.11): chat -> prompt_cost/completion_cost (unit tokens);
    images -> min/max_price_per_image (image); videos -> min/max_price_per_second
    (second); transcriptions -> min/max_price_per_minute (minute); speech ->
    symbols_cost (characters). ``vision`` applies to text/chat models only: true
    when the discovered ``inputs`` lists ``image`` or the catalog entry hints an
    image input.
    """
    group = CATEGORY_GROUP[category]
    price_unit: str | None = None
    price_from: float | None = None
    price_to: float | None = None
    if catalog_entry is not None:
        if group == "chat":
            price_unit = "tokens"
            price_from = _price(catalog_entry.get("prompt_cost"))
            price_to = _price(catalog_entry.get("completion_cost"))
        elif group == "images":
            price_unit = "image"
            price_from, price_to = _range(
                catalog_entry.get("min_price_per_image"),
                catalog_entry.get("max_price_per_image"),
            )
        elif group == "videos":
            price_unit = "second"
            price_from, price_to = _range(
                catalog_entry.get("min_price_per_second"),
                catalog_entry.get("max_price_per_second"),
            )
        elif group == "transcriptions":
            price_unit = "minute"
            price_from, price_to = _range(
                catalog_entry.get("min_price_per_minute"),
                catalog_entry.get("max_price_per_minute"),
            )
        elif group == "speech":
            price_unit = "characters"
            price_from = _price(catalog_entry.get("symbols_cost"))
            price_to = price_from

    vision = False
    inputs: list[str] = ["text"]
    if category == "text":
        discovered_inputs = (
            discovered_entry.get("inputs") if isinstance(discovered_entry, dict) else None
        )
        if isinstance(discovered_inputs, list) and discovered_inputs:
            inputs = [str(item) for item in discovered_inputs if isinstance(item, str)]
        if "image" in [i.lower() for i in inputs]:
            vision = True
        if catalog_entry is not None and _catalog_vision(catalog_entry):
            vision = True
            if "image" not in [i.lower() for i in inputs]:
                inputs = [*inputs, "image"]
    elif category == "images":
        inputs = ["text"]
    # Outputs default to text except for generators.
    outputs: list[str] = ["text"]
    if category == "images":
        outputs = ["image"]
    elif category == "videos":
        outputs = ["video"]
    elif category == "speech":
        outputs = ["audio"]
    elif category == "transcriptions":
        inputs = ["audio"]
        outputs = ["text"]

    return CatalogModelRead(
        id=model_id,
        name=_prettify(model_id),
        category=category,
        price_unit=price_unit,
        price_from=price_from,
        price_to=price_to,
        vision=vision,
        inputs=inputs,
        outputs=outputs,
    )


def _discovered_entries(discovered: list | None, group: str) -> dict[str, dict]:
    """Index discovered models of a category by id (text -> group 'chat')."""
    index: dict[str, dict] = {}
    for entry in discovered or []:
        if not isinstance(entry, dict) or entry.get("category") != group:
            continue
        model_id = entry.get("id")
        if isinstance(model_id, str) and model_id.strip():
            index[model_id] = entry
    return index


@router.get("", response_model=CatalogModelList)
async def list_catalog_models(
    settings: Annotated[Settings, Depends(get_app_settings)],
    user: Annotated[User, Depends(get_current_user)],
    category: CatalogCategory,
    provider_profile_id: uuid.UUID | None = Query(None),
    session: AsyncSession = Depends(get_session),
) -> CatalogModelList:
    """Per-category model catalog, cheaper models first (Step 2.6.11).

    Resolves the provider like ``/image-models``: an explicit (owned) profile,
    else the account's default profile, else the global default. For AITunnel
    providers the public catalog group for the category is merged with the
    profile's discovered models of the same category (de-duplicated by id). For
    any other provider only the profile's discovered models are used (empty list
    when none).

    A managed/trial user with an assigned, enabled platform provider and no own
    profile sees that platform key's per-category model lists: text -> ``models``,
    images -> ``image_models``, videos -> ``video_models``, speech ->
    ``speech_models``.
    """
    profile = None
    if provider_profile_id is not None:
        profile = await find_profile(session, user.id, provider_profile_id)
        if profile is None:
            raise NotFoundError("provider profile not found")
    elif user.default_provider_profile_id is not None:
        profile = await find_profile(session, user.id, user.default_provider_profile_id)

    # A managed/trial user without an own profile is served on the assigned
    # platform key (Step 2.10.2): its per-category model lists are the catalog.
    platform_provider = None
    if profile is None:
        platform_provider = await resolve_platform_provider_for_user(session, user)

    group = CATEGORY_GROUP[category]

    # Platform key (managed/trial, no own profile): the category's selected model
    # list on the key defines the catalog, merged with the AITunnel public group
    # for real prices when the key points at AITunnel.
    if platform_provider is not None:
        if group == "chat":
            platform_models = list(platform_provider.models)
        elif group == "images":
            platform_models = list(platform_provider.image_models or [])
        elif group == "videos":
            platform_models = list(platform_provider.video_models or [])
        elif group == "speech":
            platform_models = list(platform_provider.speech_models or [])
        else:
            # transcriptions: the platform key has no dedicated list.
            platform_models = []
        if platform_models:
            aitunnel = _is_aitunnel((platform_provider.base_url or "").strip())
            catalog: dict[str, dict] = {}
            if aitunnel:
                catalog = (await fetch_aitunnel_catalog_index()).get(group, {})
            items: dict[str, CatalogModelRead] = {
                model_id: _build_item(
                    model_id,
                    category,
                    discovered_entry=None,
                    catalog_entry=catalog.get(model_id),
                )
                for model_id in platform_models
            }
            ordered = sorted(
                items.values(),
                key=lambda item: (
                    item.price_from is None,  # priced first, then unpriced
                    item.price_from if item.price_from is not None else float("inf"),
                    item.id,
                ),
            )
            return CatalogModelList(category=category, items=ordered)

    if profile is not None:
        aitunnel = _is_aitunnel((profile.base_url or "").strip())
    else:
        aitunnel = _is_aitunnel(settings.resolved_ai_base_url)

    discovered = _discovered_entries(
        profile.discovered_models if profile is not None else None,
        group,
    )

    items: dict[str, CatalogModelRead] = {}
    if aitunnel:
        catalog = (await fetch_aitunnel_catalog_index()).get(group, {})
        for model_id in set(catalog) | set(discovered):
            items[model_id] = _build_item(
                model_id,
                category,
                discovered_entry=discovered.get(model_id),
                catalog_entry=catalog.get(model_id),
            )
    else:
        for model_id, entry in discovered.items():
            items[model_id] = _build_item(
                model_id,
                category,
                discovered_entry=entry,
                catalog_entry=None,
            )

    ordered = sorted(
        items.values(),
        key=lambda item: (
            item.price_from is None,  # priced first, then unpriced
            item.price_from if item.price_from is not None else float("inf"),
            item.id,
        ),
    )
    return CatalogModelList(category=category, items=ordered)
