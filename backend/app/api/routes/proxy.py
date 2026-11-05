"""OpenAI-совместимый прокси на /v1/* для внешних клиентов и будущего агента.

Аутентификация — ключом устройства (sk-dev-...). Ключ AITunnel подставляется
на сервере, наружу не отдаётся.
"""

import json
import time
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentApiKey, DbDep
from app.services.llm import get_provider
from app.services.llm.provider import DEFAULT_MODEL_ID
from app.services.usage_logger import add_usage

router = APIRouter(prefix="/v1", tags=["proxy"])


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/models")
async def proxy_models(key: CurrentApiKey):
    provider = get_provider()
    models = await provider.list_models()
    return {
        "object": "list",
        "data": [
            {"id": m.id, "object": "model", "created": 0, "owned_by": m.owned_by or "aitunnel"}
            for m in models
        ],
    }


@router.post("/chat/completions")
async def proxy_chat_completions(body: dict, key: CurrentApiKey, db: DbDep):
    model = body.get("model") or DEFAULT_MODEL_ID
    messages = body.get("messages") or []
    stream = bool(body.get("stream", False))

    if not messages:
        raise HTTPException(400, "messages не может быть пустым")

    provider = get_provider()

    key.last_used_at = datetime.now(timezone.utc)
    await db.commit()

    if not stream:
        completion = await provider.complete(messages, model)
        add_usage(
            db,
            user_id=key.user_id,
            api_key_id=key.id,
            model=completion.model,
            usage=completion.usage,
        )
        await db.commit()
        return {
            "id": "chatcmpl-" + uuid4().hex,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": completion.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": completion.content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": completion.usage.prompt_tokens,
                "completion_tokens": completion.usage.completion_tokens,
                "total_tokens": completion.usage.total_tokens,
                "cost_rub": completion.usage.cost_rub,
            },
        }

    async def event_stream():
        usage = None
        try:
            async for chunk in provider.stream(messages, model):
                if chunk.usage is not None:
                    usage = chunk.usage
                payload = {
                    "id": "chatcmpl-" + uuid4().hex,
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
                }
                if chunk.content:
                    payload["choices"][0]["delta"]["content"] = chunk.content
                if chunk.finish_reason:
                    payload["choices"][0]["finish_reason"] = chunk.finish_reason
                yield _sse(payload)
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": str(exc)})
        finally:
            add_usage(db, user_id=key.user_id, api_key_id=key.id, model=model, usage=usage)
            await db.commit()
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
