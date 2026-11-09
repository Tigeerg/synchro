from __future__ import annotations

from app.services.ai.base import ProviderResult
from app.services.file_summary import (
    SUMMARIZE_CHUNK,
    split_text,
    summarize_text,
)


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls += 1
        return ProviderResult(
            text=f"конспект-{self.calls}",
            input_tokens=0,
            output_tokens=0,
            cost_rub=0.0,
            model=model,
        )


def test_split_text_empty_and_short() -> None:
    assert split_text("   ") == []
    assert split_text("короткий текст") == ["короткий текст"]


def test_split_text_long_paragraph_is_chunked() -> None:
    text = "a" * (SUMMARIZE_CHUNK * 2 + 10)
    parts = split_text(text)
    assert len(parts) >= 3
    assert all(len(part) <= SUMMARIZE_CHUNK for part in parts)


async def test_summarize_text_single_chunk_one_call() -> None:
    provider = FakeProvider()
    summary = await summarize_text(provider, "m", "Небольшой документ.")
    assert summary == "конспект-1"
    assert provider.calls == 1


async def test_summarize_text_long_makes_multiple_sequential_calls() -> None:
    provider = FakeProvider()
    text = ("Пункт документа. " * 1000).strip()
    await summarize_text(provider, "m", text)
    assert provider.calls >= 2
    assert len(text) > SUMMARIZE_CHUNK
