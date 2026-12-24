"""Unit tests for deterministic answer-constraint validation (2.7.5)."""

from __future__ import annotations

from app.services.answer_constraints import check_answer_constraints

KP_PROMPT = (
    "Составь короткое коммерческое предложение. Ограничения: 170–260 слов, ровно 3 "
    "раздела с заголовками, в одном из разделов таблица. Не придумывай название "
    "своей компании и контакты — оставь [Компания] и [Контакты]."
)


def _kp_answer(words: int, headings: int, *, placeholders: bool = True) -> str:
    parts = []
    for index in range(headings):
        parts.append(f"## Раздел {index + 1}")
    body = " ".join(["слово"] * words)
    if placeholders:
        body += " [Компания] [Контакты]"
    parts.append(body)
    return "\n\n".join(parts)


def test_valid_kp_like_answer_passes() -> None:
    answer = _kp_answer(180, 3)
    assert check_answer_constraints(KP_PROMPT, answer) == []


def test_kp_like_violations_report_exact_reasons() -> None:
    answer = _kp_answer(120, 2, placeholders=False)
    violations = check_answer_constraints(KP_PROMPT, answer)
    text = "\n".join(violations)
    assert "объём ответа" in text
    assert "170–260" in text
    assert "ровно 3 раздела" in text
    assert "[Компания]" in text and "[Контакты]" in text


def test_exact_word_and_section_constraints() -> None:
    assert check_answer_constraints("Ровно 5 слов", "раз два три четыре пять") == []
    assert check_answer_constraints("Ровно 5 слов", "раз два три") != []
    assert check_answer_constraints("Не более 3 слов", "раз два") == []
    assert check_answer_constraints("Не более 3 слов", "раз два три четыре") != []


def test_code_single_block_and_five_asserts() -> None:
    prompt = (
        "Напиши функцию на Python. Верни код в одном блоке ```python и после него "
        "5 примеров assert."
    )
    valid = (
        "```python\n"
        "def f(x):\n    return x\n"
        "assert f(1) == 1\nassert f(2) == 2\nassert f(3) == 3\n"
        "assert f(4) == 4\nassert f(5) == 5\n"
        "```"
    )
    assert check_answer_constraints(prompt, valid) == []

    split_blocks = (
        "```python\ndef f(x):\n    return x\n```\n\n"
        "```python\nassert f(1) == 1\nassert f(2) == 2\nassert f(3) == 3\n"
        "assert f(4) == 4\n```"
    )
    violations = check_answer_constraints(prompt, split_blocks)
    text = "\n".join(violations)
    assert "ровно один блок кода" in text
    assert "нужно 5 примеров assert" in text


def test_no_constraints_returns_empty() -> None:
    assert check_answer_constraints("Расскажи анекдот", "Короткий анекдот.") == []
    assert check_answer_constraints("", "Ответ") == []
    assert check_answer_constraints("Ровно 5 слов", "") == []
