from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.ai.base import ProviderError, ProviderMessage

NO_USER_MESSAGE = "Провайдер не получил сообщение пользователя."


@dataclass(frozen=True)
class ProviderTurn:
    role: str
    content: str
    images: tuple[str, ...] = ()


def normalize_conversation(
    messages: Sequence[ProviderMessage], *, assistant_role: str
) -> list[ProviderTurn]:
    """Collapse internal history into an alternating user/assistant transcript.

    Gemini and Anthropic reject transcripts that start with an assistant turn, while
    the memory window is a raw last-N slice and may start mid-dialog. Leading assistant
    turns are dropped and same-role neighbours are merged so the payload stays valid.
    """
    turns: list[ProviderTurn] = []
    started = False
    for message in messages:
        if message.role == "system":
            continue
        role = assistant_role if message.role == "assistant" else "user"
        if not started:
            if role != "user":
                continue
            started = True
        if turns and turns[-1].role == role:
            previous = turns[-1]
            turns[-1] = ProviderTurn(
                role=role,
                content=f"{previous.content}\n\n{message.content}",
                images=(*previous.images, *message.images),
            )
        else:
            turns.append(ProviderTurn(role=role, content=message.content, images=message.images))
    if not turns:
        raise ProviderError(NO_USER_MESSAGE)
    return turns
