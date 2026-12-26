"""Automatic document retrieval block for chat context (RAG step 5.5a).

Before answering, the assistant receives the most relevant fragments of the
documents available to the current chat (project files or chat attachments),
found with the hybrid ``search_chunks`` service and capped by
``doc_retrieval_max_fragments`` / ``doc_retrieval_max_chars``. Any retrieval
error is logged safely and swallowed so the chat continues without the block.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services import doc_search as doc_search_module
from app.services.doc_search import search_chunks
from app.services.workspace import current_version_condition

logger = logging.getLogger(__name__)

DOC_RETRIEVAL_HEADER = "Найдено в ваших документах (фрагменты могут быть неполными):"
DOC_RETRIEVAL_RULE = (
    "Правило: опирайся на эти фрагменты, если они относятся к вопросу; при использовании "
    "укажи источник — имя файла и строки (например: «договор.docx, строки 12–18»). "
    "Цитируй дословно только текст из фрагмента и не указывай номера строк, которых во "
    "фрагменте нет. Не выдумывай цитаты и не ссылайся на фрагменты, которых нет. "
    "Если в найденных фрагментах ответа нет — прямо скажи, что в документах это не найдено."
)
_ORIGINAL_SEARCH_CHUNKS = search_chunks


async def _call_search_chunks(
    session: AsyncSession,
    user: User,
    query: str,
    *,
    file_ids: list,
    limit: int,
    settings: Settings,
):
    # Allow tests/tools to patch either this module or services.doc_search.
    fn = (
        search_chunks
        if search_chunks is not _ORIGINAL_SEARCH_CHUNKS
        else doc_search_module.search_chunks
    )
    return await fn(
        session,
        user,
        query,
        file_ids=file_ids,
        limit=limit,
        settings=settings,
    )


async def _available_file_ids(
    session: AsyncSession,
    conversation: Conversation,
) -> list:
    if conversation.project_id is not None:
        rows = await session.scalars(
            select(WorkspaceFile.id).where(
                WorkspaceFile.user_id == conversation.user_id,
                WorkspaceFile.project_id == conversation.project_id,
                current_version_condition(),
            )
        )
        return list(rows)
    rows = await session.scalars(
        select(ConversationAttachment.file_id)
        .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
        .where(
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.user_id == conversation.user_id,
            WorkspaceFile.user_id == conversation.user_id,
            current_version_condition(),
        )
        .distinct()
    )
    return list(rows)


async def build_documents_retrieval_context(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    query: str,
) -> str | None:
    """Return a system block with relevant document fragments, or ``None``."""
    if not settings.doc_retrieval_enabled:
        return None
    if not isinstance(query, str) or len(query.strip()) < 3:
        return None
    try:
        max_fragments = int(settings.doc_retrieval_max_fragments)
        max_chars = int(settings.doc_retrieval_max_chars)
        if max_fragments <= 0 or max_chars <= 0:
            return None
        file_ids = await _available_file_ids(session, conversation)
        if not file_ids:
            return None
        user = await session.get(User, conversation.user_id)
        if user is None:
            return None
        results = await _call_search_chunks(
            session,
            user,
            query,
            file_ids=file_ids,
            limit=max_fragments,
            settings=settings,
        )
        if not results:
            return None

        prefix = f"chat-{conversation.id}/" if conversation.project_id is None else None
        parts: list[str] = []
        used_chars = 0
        for item in results:
            if len(parts) >= max_fragments or used_chars >= max_chars:
                break
            try:
                score = float(item.get("score") or 0)
            except (TypeError, ValueError):
                continue
            if score <= 0:
                continue
            text = str(item.get("text") or "")
            if not text.strip():
                continue
            remaining = max_chars - used_chars
            if remaining <= 0:
                break
            if len(text) > remaining:
                text = text[:remaining]
            path = str(item.get("path") or item.get("name") or "")
            if prefix and path.startswith(prefix):
                path = path[len(prefix) :]
            start_line = int(item.get("start_line") or 1)
            end_line = int(item.get("end_line") or start_line)
            parts.append(f"--- {path} (строки {start_line}–{end_line}) ---\n{text}")
            used_chars += len(text)
        if not parts:
            return None
        return "\n".join([DOC_RETRIEVAL_HEADER, *parts, DOC_RETRIEVAL_RULE])
    except Exception as exc:  # noqa: BLE001 - retrieval must never break the chat
        logger.warning(
            "doc_retrieval_failed",
            extra={"error_type": type(exc).__name__},
        )
        return None
