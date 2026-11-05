from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol


class ProviderError(RuntimeError):
    """A model provider failed; the message is safe to show to the user."""


@dataclass(frozen=True)
class ProviderMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ProviderChunk:
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_rub: float = 0.0
    model: str | None = None


@dataclass(frozen=True)
class ProviderResult:
    text: str
    input_tokens: int
    output_tokens: int
    cost_rub: float
    model: str
    finish_reason: str | None = None


class ChatProvider(Protocol):
    name: str

    def stream(
        self, messages: Sequence[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]: ...

    async def complete(self, messages: Sequence[ProviderMessage], model: str) -> ProviderResult: ...
