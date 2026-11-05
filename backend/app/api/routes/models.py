from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_app_settings, get_current_user
from app.core.config import Settings
from app.models.user import User
from app.schemas.chat import ModelList, ModelRead

router = APIRouter(prefix="/models", tags=["models"])

_DISPLAY_NAMES = {
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.1-pro-preview": "Gemini 3.1 Pro",
    "gemini-2.5-flash": "Gemini 2.5 Flash",
    "gemini-2.5-pro": "Gemini 2.5 Pro",
    "deepseek-v4-pro": "DeepSeek V4 Pro",
    "deepseek-v4-flash": "DeepSeek V4 Flash",
    "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "deepseek-chat": "DeepSeek Chat",
}


@router.get("", response_model=ModelList)
async def list_models(
    settings: Settings = Depends(get_app_settings),
    _: User = Depends(get_current_user),
) -> ModelList:
    return ModelList(
        default_model=settings.default_model,
        provider=settings.ai_provider,
        models=[
            ModelRead(
                id=model,
                name=_DISPLAY_NAMES.get(model, model.replace("-", " ").title()),
                provider=settings.ai_provider,
            )
            for model in settings.model_list
        ],
    )
