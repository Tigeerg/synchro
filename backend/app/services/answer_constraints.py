"""Validation of explicit numeric/format constraints in a user's prompt.

The model is asked to follow exact constraints (word range, number of sections,
single code block, N assert examples, placeholders). This module turns those
constraints into deterministic checks so the chat loop can regenerate an answer
once with a precise correction instead of shipping a visible violation.
"""

from __future__ import annotations

import re

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*")
_HEADING_RE = re.compile(r"(?m)^\s*(?:#{1,6}\s+.+|\*\*[^*\n]+\*\*)\s*$")
_FENCE_RE = re.compile(r"```([\w+-]*)[ \t]*\n(.*?)```", re.DOTALL)
_ASSERT_LINE_RE = re.compile(r"(?m)^\s*assert\b")


def _word_bounds(prompt: str) -> tuple[int, int] | None:
    low = prompt.lower()
    match = re.search(r"от\s+(\d+)\s+до\s+(\d+)\s+слов", low)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"(\d+)\s*[–—−-]\s*(\d+)\s*слов", low)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"ровно\s+(\d+)\s+слов", low)
    if match:
        value = int(match.group(1))
        return value, value
    match = re.search(r"не\s+более\s+(\d+)\s+слов", low)
    if match:
        return 0, int(match.group(1))
    match = re.search(r"не\s+менее\s+(\d+)\s+слов", low)
    if match:
        return int(match.group(1)), 10**9
    return None


def check_answer_constraints(prompt: str, answer: str) -> list[str]:
    """Return human-readable violations of explicit constraints in ``prompt``.

    Empty list means no known explicit constraints were found or all passed.
    """
    if not prompt or not answer:
        return []
    low = prompt.lower()
    violations: list[str] = []

    bounds = _word_bounds(prompt)
    if bounds is not None:
        count = len(_WORD_RE.findall(answer))
        lower, upper = bounds
        if not lower <= count <= upper:
            if lower == upper:
                expected = f"{lower}"
            elif upper >= 10**8:
                expected = f"не менее {lower}"
            elif lower == 0:
                expected = f"не более {upper}"
            else:
                expected = f"{lower}–{upper}"
            violations.append(f"объём ответа {count} слов, требуется {expected}")

    sections = re.search(r"ровно\s+(\d+)\s+раздел", low)
    if sections:
        expected = int(sections.group(1))
        found = len(_HEADING_RE.findall(answer))
        if found != expected:
            violations.append(f"нужно ровно {expected} раздела с заголовками, найдено {found}")

    blocks = _FENCE_RE.findall(answer)
    one_block = re.search(r"одн\w*\s+блок", low) is not None
    if one_block and ("python" in low or "код" in low):
        if len(blocks) != 1:
            violations.append(f"нужен ровно один блок кода, найдено {len(blocks)}")
        elif "python" in low and blocks[0][0].lower() not in {"python", "py"}:
            violations.append("блок кода должен быть помечен как ```python")

    asserts = re.search(r"(\d+)\s+(?:пример\w*\s+)?assert", low)
    if asserts is None:
        asserts = re.search(r"assert\w*\s*[:\-—]?\s*(\d+)", low)
    if asserts:
        expected = int(asserts.group(1))
        code_body = "\n".join(body for _lang, body in blocks) if blocks else answer
        found = len(_ASSERT_LINE_RE.findall(code_body))
        if found < expected:
            violations.append(f"нужно {expected} примеров assert в блоке кода, найдено {found}")

    if any(token in low for token in ("оставь", "плейсхолдер", "placeholder", "не придумывай")):
        placeholders = list(dict.fromkeys(re.findall(r"\[[А-ЯA-Z][^\]]{1,40}\]", prompt)))
        missing = [item for item in placeholders if item not in answer]
        if missing:
            violations.append("не хватает обязательных плейсхолдеров: " + ", ".join(missing))
    return violations
