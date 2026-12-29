"""Unit tests for deterministic answer-constraint validation (2.7.5)."""

from __future__ import annotations

from app.services.answer_constraints import check_answer_constraints, constraint_reminder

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


def test_headings_must_be_markdown_when_headings_requested() -> None:
    answer = (
        "**1. Первый**\n\n" + " ".join(["слово"] * 180) + " [Компания] [Контакты]\n\n"
        "**2. Второй**\n\nТекст\n\n**3. Третий**\n\nТекст"
    )
    violations = check_answer_constraints(KP_PROMPT, answer)
    assert any("markdown-заголовками" in item for item in violations)


def test_assert_all_generator_is_rejected() -> None:
    prompt = "Верни код в одном блоке ```python и 5 примеров assert."
    answer = (
        "```python\n"
        "assert f(1) == 1\nassert f(2) == 2\nassert f(3) == 3\nassert f(4) == 4\n"
        "assert all(f(x) == x for x in range(5))\n"
        "```"
    )
    violations = check_answer_constraints(prompt, answer)
    assert any("отдельным простым" in item for item in violations)


def test_key_changes_extra_peps_and_items_are_rejected() -> None:
    prompt = (
        "Проверь последнюю версию Python и назови 3 ключевых изменения из её раздела What's New."
    )
    good = (
        "## Изменения\n\n"
        "1. PEP 810 — lazy import\n"
        "2. PEP 814 — frozendict\n"
        "3. PEP 661 — sentinel\n\n"
        "**Источники**\n"
        "- https://docs.python.org/3/whatsnew/3.15.html#pep-686\n"
    )
    assert check_answer_constraints(prompt, good) == []

    extra = (
        "1. PEP 810 — lazy import\n"
        "2. PEP 814 — frozendict\n"
        "3. PEP 661 — sentinel\n\n"
        "Дополнительно: PEP 686 и PEP 798.\n"
    )
    violations = check_answer_constraints(prompt, extra)
    assert any("в ответе упомянуто 5 PEP" in item for item in violations)


def test_research_links_and_source_confirmation_are_required() -> None:
    prompt = (
        "Проверь по официальным источникам последнюю стабильную версию Python и назови "
        "3 ключевых изменения. Дай ссылки на использованные страницы. Если не удалось "
        "открыть источник — честно скажи об этом."
    )
    no_links = "1. PEP 810\n2. PEP 814\n3. PEP 661\nОфициальные страницы открылись."
    violations = check_answer_constraints(prompt, no_links)
    assert any("ссылки на использованные страницы" in item for item in violations)

    no_confirmation = (
        "1. PEP 810\n2. PEP 814\n3. PEP 661\n- https://docs.python.org/3/whatsnew/3.15.html"
    )
    violations = check_answer_constraints(prompt, no_confirmation)
    assert any("подтверди, что источники открылись" in item for item in violations)

    honest_failure = (
        "1. PEP 810\n2. PEP 814\n3. PEP 661\n"
        "- https://docs.python.org/3/whatsnew/3.15.html\n"
        "Не удалось открыть страницу загрузок."
    )
    assert check_answer_constraints(prompt, honest_failure) == []


def test_research_other_python_branches_are_rejected() -> None:
    prompt = "Проверь последнюю стабильную версию Python и назови 3 ключевых изменения."
    good = (
        "Последняя стабильная версия — Python 3.15.3 (ветка 3.15, базовый релиз 3.15.0).\n"
        "1. PEP 810\n2. PEP 814\n3. PEP 661\n"
        "- https://www.python.org/downloads/\n"
        "Официальные страницы открылись."
    )
    assert check_answer_constraints(prompt, good) == []

    extra_branch = good + "\nТакже Python 3.14.11 вышел в тот же день."
    violations = check_answer_constraints(prompt, extra_branch)
    assert any("другие ветки Python (3.14)" in item for item in violations)


def test_constraint_reminder_lists_only_explicit_limits() -> None:
    assert constraint_reminder("Сколько будет 2+2?") == ""
    reminder = constraint_reminder(
        "Напиши текст 170–260 слов, ровно 3 раздела с заголовками, оставь "
        "[Компания] и 5 примеров assert в одном блоке кода Python."
    )
    assert "170–260 слов" in reminder
    assert "ровно 3 markdown-заголовка" in reminder
    assert "один блок ```python" in reminder
    assert "5 отдельных простых assert" in reminder
    assert "[Компания]" in reminder


def test_english_caps_commas_and_sentence_limits() -> None:
    prompt = "Write an essay about Alvin and the Chipmunks in English and in all capital letters."
    assert check_answer_constraints(prompt, "ALVIN AND THE CHIPMUNKS IN 1980S.") == []
    assert check_answer_constraints(prompt, "Alvin and the Chipmunks in 1980s.")
    assert check_answer_constraints(prompt, "ALVIN AND THE CHIPMUNKS IN 1980s.")
    assert check_answer_constraints("Write a post without commas.", "One two three.") == []
    assert check_answer_constraints("Write a post without commas.", "One, two.")
    assert check_answer_constraints("Write less than 3 sentences.", "One. Two.") == []
    assert check_answer_constraints("Write less than 3 sentences.", "One. Two. Three.")
    assert check_answer_constraints("Write exactly 2 sentences.", "One. Two.") == []
    assert check_answer_constraints("Write exactly 2 sentences.", "One. Two. Three.")
    assert "uppercase" in constraint_reminder(prompt)
    assert "no commas" in constraint_reminder("Write a post without commas.")
