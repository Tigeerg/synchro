"""Human-friendly display names for model ids.

Shared by the chat catalog (`catalog_models`) and image catalog (`image_models`)
routes so the prettify rule lives in one place (code audit 2026-11-15).
"""

from __future__ import annotations

import re


def prettify_model_id(model_id: str) -> str:
    """Human-friendly display name: ``gpt-image-1`` -> ``Gpt Image 1``."""
    value = re.sub(r"[-_]+", " ", model_id).strip()
    if not value:
        return model_id
    return value[:1].upper() + value[1:]
