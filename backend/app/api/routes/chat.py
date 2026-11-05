import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DbDep
from app.models.conversation import Conversation, Message
from app.models.usage import UsageLog
from app.schemas.chat import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    SendMessageRequest,
)
from app.services.llm import get_provider
from app.services.llm.provider import DEFAULT_MODEL_ID
from app.services.usage_logger import add_usage

router = APIRouter(prefix="/conversations", tags=["chat"])


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _get_owned_conversation(conversation_id: int, user: CurrentUser, db: DbDep) -> Conversation:
    result = await db.execute(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(404, "Чат не найден")
    return conv


async def _build_history(conversation_id: int, db: DbDep) -> list[dict]:
    result = await db.execute(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    )
    return [{"role": m.role, "content": m.content} for m in result.scalars()]


@router.get("", response_model=list[ConversationOut])
async def list_conversations(user: CurrentUser, db: DbDep):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(body: ConversationCreate, user: CurrentUser, db: DbDep):
    conv = Conversation(user_id=user.id, title=body.title or "Новый чат", model=body.model)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: int, user: CurrentUser, db: DbDep):
    return await _get_owned_conversation(conversation_id, user, db)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: int, user: CurrentUser, db: DbDep):
    conv = await _get_owned_conversation(conversation_id, user, db)
    await db.delete(conv)
    await db.commit()
    return None


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: int, body: SendMessageRequest, user: CurrentUser, db: DbDep
) -> StreamingResponse:
    conv = await _get_owned_conversation(conversation_id, user, db)
    model = body.model or conv.model or DEFAULT_MODEL_ID

    # Сохраняем сообщение пользователя и обновляем чат до стриминга.
    db.add(Message(conversation_id=conv.id, role="user", content=body.content))
    if not conv.title or conv.title == "Новый чат":
        conv.title = body.content[:80]
    conv.model = model
    await db.commit()

    history = await _build_history(conv.id, db)
    provider = get_provider()

    async def event_stream():
        chunks: list[str] = []
        usage = None
        try:
            async for chunk in provider.stream(history, model):
                if chunk.usage is not None:
                    usage = chunk.usage
                if chunk.content:
                    chunks.append(chunk.content)
                    yield _sse(
                        {
                            "id": f"chatcmpl-{conversation_id}",
                            "object": "chat.completion.chunk",
                            "model": model,
                            "choices": [
                                {"index": 0, "delta": {"content": chunk.content}, "finish_reason": None}
                            ],
                        }
                    )
                if chunk.finish_reason:
                    pass
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": str(exc)})
        finally:
            text = "".join(chunks)
            db.add(
                Message(
                    conversation_id=conv.id,
                    role="assistant",
                    content=text,
                    model=model,
                )
            )
            add_usage(db, user_id=user.id, api_key_id=None, model=model, usage=usage)
            await db.commit()
            yield _sse(
                {
                    "id": f"chatcmpl-{conversation_id}",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
            )
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
