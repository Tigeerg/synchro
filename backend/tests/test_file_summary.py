from __future__ import annotations

import pytest

from app.services.ai.base import ProviderResult
from app.services.file_summary import (
    SUMMARIZE_CHUNK,
    SUMMARY_MAX,
    split_text,
    summarize_text,
)


class FakeProvider:
    name = "fake"

    def __init__(self, size: int = 0) -> None:
        self.calls = 0
        self.size = size

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls += 1
        text = "я" * self.size if self.size else f"конспект-{self.calls}"
        return ProviderResult(
            text=text,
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


async def test_summarize_text_reduces_long_partials_under_cap() -> None:
    provider = FakeProvider(size=800)
    text = ("Пункт документа. " * 2000).strip()
    result = await summarize_text(provider, "m", text)
    assert len(result) <= SUMMARY_MAX
    # Reduction adds passes beyond the initial per-chunk summarisation.
    assert provider.calls > 3


async def test_summarize_text_collects_usage_in_out() -> None:
    """BUG-025: every conspect LLM round is reported via ``usage_out``."""
    from dataclasses import replace

    records: list[tuple[int, int, float]] = []

    class MeterProvider(FakeProvider):
        async def complete(self, messages, model, tools=()):  # noqa: ANN001
            result = await super().complete(messages, model, tools=tools)
            return replace(result, input_tokens=7, output_tokens=3, cost_rub=0.42)

    await summarize_text(MeterProvider(), "m", "Документ." * 200, usage_out=records)
    assert records, "usage_out must collect at least one LLM round"
    assert all(
        in_t == 7 and out_t == 3 and cost == pytest.approx(0.42) for in_t, out_t, cost in records
    )
