"""Абстракция LLM-провайдера: единый интерфейс для AITunnel и mock-заглушки."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

DEFAULT_MODEL_ID = "deepseek-v4-pro"


@dataclass
class ModelInfo:
    id: str
    owned_by: str | None = None
    context_length: int | None = None
    input_cost: float | None = None  # ₽ / 1M токенов
    output_cost: float | None = None  # ₽ / 1M токенов


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_rub: float | None = None


@dataclass
class Completion:
    content: str
    model: str
    usage: Usage = field(default_factory=Usage)


@dataclass
class StreamChunk:
    content: str = ""
    finish_reason: str | None = None
    usage: Usage | None = None


# Статический каталог. Актуализировать живым каталогом + ценами в Фазе 4
# (публичный эндпоинт GET /public/aitunnel/models/chat и usage.cost_rub).
DEFAULT_MODELS: list[ModelInfo] = [
    ModelInfo(
        id="deepseek-v4-pro", owned_by="deepseek", context_length=1_048_576,
        input_cost=174.0, output_cost=348.0,
    ),
    ModelInfo(
        id="deepseek-v4.1-flash", owned_by="deepseek", context_length=1_048_576,
        input_cost=13.58, output_cost=33.6,
    ),
    ModelInfo(
        id="deepseek-v3.2", owned_by="deepseek", context_length=163_840,
        input_cost=5.6, output_cost=84.0,
    ),
    ModelInfo(
        id="deepseek-chat-v3.1", owned_by="deepseek", context_length=163_840,
        input_cost=5.6, output_cost=84.0,
    ),
    ModelInfo(
        id="gpt-4o", owned_by="openai", context_length=128_000,
        input_cost=250.0, output_cost=2000.0,
    ),
    ModelInfo(id="claude-sonnet-4.5", owned_by="anthropic", context_length=200_000),
    ModelInfo(id="gemini-2.5-pro", owned_by="google", context_length=1_048_576),
    ModelInfo(id="kimi-k2", owned_by="moonshotai", context_length=200_000),
]


class LLMProvider(ABC):
    @abstractmethod
    async def list_models(self) -> list[ModelInfo]: ...

    @abstractmethod
    async def complete(self, messages: list[dict], model: str) -> Completion: ...

    @abstractmethod
    def stream(self, messages: list[dict], model: str) -> AsyncIterator[StreamChunk]: ...
