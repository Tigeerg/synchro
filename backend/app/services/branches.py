from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.models.user import User
from app.schemas.branch import BranchList, BranchRead
from app.schemas.chat import MessageList, MessageRead
from app.services.ai.base import ProviderMessage
from app.services.errors import ConflictError, NotFoundError
from app.services.memory import DEFAULT_SYSTEM_PROMPT, MAX_CONTEXT_CHARS

DEFAULT_BRANCH_TITLE = "Ветка"


def _to_read(branch: ConversationBranch, message_count: int) -> BranchRead:
    return BranchRead(
        id=branch.id,
        conversation_id=branch.conversation_id,
        parent_message_id=branch.parent_message_id,
        title=branch.title,
        message_count=message_count,
        created_at=branch.created_at,
        updated_at=branch.updated_at,
        run_status=getattr(branch, "run_status", "idle") or "idle",
        started_at=getattr(branch, "started_at", None),
        finished_at=getattr(branch, "finished_at", None),
    )


async def list_branches(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
) -> BranchList:
    """Return the branches of ``conversation`` (must already be owned)."""
    branches = list(
        await session.scalars(
            select(ConversationBranch)
            .where(ConversationBranch.conversation_id == conversation.id)
            .order_by(ConversationBranch.created_at.asc())
        )
    )
    if not branches:
        return BranchList(items=[])
    # One grouped count query instead of N per-branch queries (avoids N+1).
    rows = await session.execute(
        select(Message.branch_id, func.count(Message.id))
        .where(Message.branch_id.in_([branch.id for branch in branches]))
        .group_by(Message.branch_id)
    )
    counts: dict[uuid.UUID, int] = {branch_id: count for branch_id, count in rows.all()}
    items = [_to_read(branch, counts.get(branch.id, 0)) for branch in branches]
    return BranchList(items=items)


async def create_branch(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    parent_message_id: uuid.UUID,
) -> ConversationBranch:
    """Root a new branch at a main-thread message of ``conversation``.

    The parent must belong to the conversation and live in the main thread
    (``branch_id IS NULL``); anything else is a 404. Flow chats do not support
    branches: their memory/promote pipeline works on the single main thread.
    """
    if conversation.mode == "flow":
        raise ConflictError("branches are not supported in flow chats")
    parent = await session.scalar(
        select(Message).where(
            Message.id == parent_message_id,
            Message.conversation_id == conversation.id,
        )
    )
    if parent is None:
        raise NotFoundError("parent message not found in this conversation")
    if parent.branch_id is not None:
        raise NotFoundError("parent message must be in the main thread")

    branch = ConversationBranch(
        conversation_id=conversation.id,
        parent_message_id=parent.id,
        user_id=user.id,
        title=DEFAULT_BRANCH_TITLE,
    )
    session.add(branch)
    await session.commit()
    await session.refresh(branch)
    return branch


async def get_owned_branch(
    session: AsyncSession,
    user: User,
    branch_id: uuid.UUID,
) -> ConversationBranch:
    branch = await session.scalar(
        select(ConversationBranch).where(
            ConversationBranch.id == branch_id,
            ConversationBranch.user_id == user.id,
        )
    )
    if branch is None:
        raise NotFoundError("branch not found")
    return branch


async def delete_branch(
    session: AsyncSession,
    user: User,
    branch: ConversationBranch,
) -> None:
    """Delete a branch and its messages, leaving the main thread untouched."""
    await session.execute(delete(Message).where(Message.branch_id == branch.id))
    await session.delete(branch)
    await session.commit()


async def list_branch_messages(
    session: AsyncSession,
    user: User,
    branch: ConversationBranch,
) -> MessageList:
    rows = list(
        await session.scalars(
            select(Message).where(Message.branch_id == branch.id).order_by(Message.sequence.asc())
        )
    )
    from app.services.messages import attach_message_steps

    items = [MessageRead.model_validate(item) for item in rows]
    return MessageList(items=await attach_message_steps(session, items), has_more=False)


async def merge_branch(
    session: AsyncSession,
    user: User,
    branch: ConversationBranch,
    content: str,
) -> Message:
    """Copy the branch's outcome into the main thread as a user message."""
    last_sequence = (
        await session.scalar(
            select(func.max(Message.sequence)).where(
                Message.conversation_id == branch.conversation_id,
                Message.branch_id.is_(None),
            )
        )
        or 0
    )
    message = Message(
        conversation_id=branch.conversation_id,
        sequence=last_sequence + 1,
        role=MessageRole.user,
        content=content,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)
    return message


async def build_branch_context(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
    branch: ConversationBranch,
) -> list[ProviderMessage]:
    """Build the model context for one branch turn.

    The context is the main-thread history up to and including the parent
    message (plus the rolling summary) followed by this branch's own messages,
    so the model sees the chat state at the branch point and only the branch's
    diverging exchange.
    """
    parent = await session.get(Message, branch.parent_message_id)
    if parent is None:
        raise NotFoundError("branch parent message not found")

    main_history = list(
        await session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.branch_id.is_(None),
                Message.sequence <= parent.sequence,
            )
            .order_by(Message.sequence.asc())
        )
    )
    branch_messages = list(
        await session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.branch_id == branch.id,
            )
            .order_by(Message.sequence.asc())
        )
    )

    messages: list[ProviderMessage] = [
        ProviderMessage(
            role="system",
            content=conversation.system_prompt or DEFAULT_SYSTEM_PROMPT,
        )
    ]
    if conversation.summary:
        messages.append(
            ProviderMessage(
                role="system",
                content=f"Conversation summary so far:\n{conversation.summary}",
            )
        )
    messages.extend(
        ProviderMessage(role=item.role.value, content=item.content[: settings.max_message_chars])
        for item in main_history
    )
    messages.extend(
        ProviderMessage(role=item.role.value, content=item.content[: settings.max_message_chars])
        for item in branch_messages
    )
    return _trim_to_budget(messages)


def _trim_to_budget(messages: list[ProviderMessage]) -> list[ProviderMessage]:
    system = [item for item in messages if item.role == "system"]
    conversational = [item for item in messages if item.role != "system"]
    budget = MAX_CONTEXT_CHARS - sum(len(item.content) for item in system)
    kept: list[ProviderMessage] = []
    for item in reversed(conversational):
        if len(item.content) > budget:
            break
        kept.append(item)
        budget -= len(item.content)
    kept.reverse()
    return system + kept
