from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol


class ProviderError(RuntimeError):
    """A model provider failed; the message is safe to show to the user."""


def parse_data_url(url: str) -> tuple[str, str] | None:
    """Split a ``data:<mime>;base64,<data>`` URL into (mime, base64 data).

    Returns ``None`` for anything that is not a base64 data URL, so adapters can
    fall back to a plain text message instead of sending garbage.
    """
    if not url.startswith("data:") or "," not in url:
        return None
    header, _, data = url.partition(",")
    if ";base64" not in header:
        return None
    mime = header[len("data:") :].split(";", 1)[0] or "image/png"
    return mime, data


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call, described with JSON Schema parameters."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """A model request to run a tool. Arguments are an opaque JSON string."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ProviderMessage:
    role: str
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    # Multimodal image inputs for vision models, as data URLs
    # (``data:image/png;base64,...``). Empty for text-only messages so existing
    # adapters keep the plain ``content`` string. Adapters that support images
    # expand these into image content parts; others may ignore them.
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderChunk:
    text: str = ""
    reasoning: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_rub: float = 0.0
    model: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    # Streaming finish_reason once the provider closes the response. Lets the
    # caller distinguish a genuine empty completion from truncation by the
    # output-token limit ("length"), which is what reasoning models often hit.
    finish_reason: str | None = None
    # The provider response id (e.g. AITunnel "chat-..." / "img-..."). Carried
    # through the plumbing so an exact per-request cost can be looked up later.
    request_id: str | None = None


@dataclass(frozen=True)
class ProviderResult:
    text: str
    input_tokens: int
    output_tokens: int
    cost_rub: float
    model: str
    finish_reason: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    # Provider response id, mirrored from the completion body (AITunnel).
    request_id: str | None = None


class ChatProvider(Protocol):
    name: str

    def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]: ...

    async def complete(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResult: ...
