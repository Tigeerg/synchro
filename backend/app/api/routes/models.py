from fastapi import APIRouter

from app.schemas.chat import ModelInfoOut
from app.services.llm import get_provider

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=list[ModelInfoOut])
async def list_models():
    provider = get_provider()
    models = await provider.list_models()
    return [
        ModelInfoOut(
            id=m.id,
            owned_by=m.owned_by,
            context_length=m.context_length,
            input_cost=m.input_cost,
            output_cost=m.output_cost,
        )
        for m in models
    ]
