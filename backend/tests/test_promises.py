from __future__ import annotations

from datetime import UTC, datetime

from app.services.promises import extract_promises

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=UTC)  # Monday


def test_extracts_relative_and_weekday_promises() -> None:
    text = "Созвонимся в среду по проекту. Пришлю отчёт завтра. Оплачу до пятницы. Погода отличная."
    hits = extract_promises(text, now=NOW)
    by_text = {hit.text: hit for hit in hits}

    assert "Созвонимся в среду по проекту." in by_text
    assert by_text["Созвонимся в среду по проекту."].kind == "event"
    assert by_text["Созвонимся в среду по проекту."].due_at == "2026-11-18"

    assert by_text["Пришлю отчёт завтра."].kind == "task"
    assert by_text["Пришлю отчёт завтра."].due_at == "2026-11-17"

    assert by_text["Оплачу до пятницы."].due_at == "2026-11-20"

    # A sentence with no commitment verb is not reported.
    assert "Погода отличная." not in by_text


def test_promises_without_time_are_ignored() -> None:
    assert extract_promises("Пришлю отчёт когда-нибудь.", now=NOW) == []
    assert extract_promises("", now=NOW) == []


def test_through_n_days() -> None:
    hits = extract_promises("Позвоню через 3 дня.", now=NOW)
    assert len(hits) == 1
    assert hits[0].due_at == "2026-11-19"
    assert hits[0].kind == "event"
