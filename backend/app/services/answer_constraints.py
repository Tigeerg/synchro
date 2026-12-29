"""Validation of explicit numeric/format constraints in a user's prompt.

The model is asked to follow exact constraints (word range, number of sections,
single code block, N assert examples, placeholders). This module turns those
constraints into deterministic checks so the chat loop can regenerate an answer
once with a precise correction instead of shipping a visible violation.
"""

from __future__ import annotations

import re
from collections import Counter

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


_EN_UPPER_RE = re.compile(
    r"(?i)\b(?:all\s+capital(?:\s+letters)?|all\s+uppercase|in\s+all\s+caps|all\s+caps|"
    r"all\s+letters\s+(?:in\s+)?(?:capital|uppercase))\b"
)
_EN_LOWER_RE = re.compile(
    r"(?i)\b(?:all\s+lowercase|all\s+lower\s+case|all\s+letters\s+(?:in\s+)?(?:lower|lowercase)|"
    r"no\s+capital\s+letters|no\s+uppercase\s+letters)\b"
)
_EN_NO_COMMA_RE = re.compile(
    r"(?i)(?:\bno\s+commas?\b|\bwithout\s+commas?\b|"
    r"\b(?:do\s+not|don't)\s+use\s+(?:any\s+)?commas?\b|\bavoid\s+(?:using\s+)?commas?\b)"
)
_EN_SENTENCE_RE = re.compile(
    r"(?i)\b(less\s+than|fewer\s+than|under|at\s+most|no\s+more\s+than|exactly|at\s+least)"
    r"\s+(\d+)\s+sentences?\b"
)
_EN_SENTENCE_COUNT_RE = re.compile(r"[^.!?]+(?:[.!?]+(?:\s|$)|$)")


def _english_sentence_count(text: str) -> int:
    return len(
        [part for part in _EN_SENTENCE_COUNT_RE.findall(text) if part.strip(" \n\t.!?\"'")] or []
    )


def _english_constraint_violations(prompt: str, answer: str) -> list[str]:
    violations: list[str] = []
    upper = bool(_EN_UPPER_RE.search(prompt))
    lower = bool(_EN_LOWER_RE.search(prompt)) and not upper
    if upper:
        if any(char.isalpha() and ord(char) < 128 and char.islower() for char in answer):
            violations.append("all English letters must be uppercase (use 1980S, not 1980s)")
    elif lower:
        if any(char.isalpha() and ord(char) < 128 and char.isupper() for char in answer):
            violations.append("all English letters must be lowercase")
    if _EN_NO_COMMA_RE.search(prompt) and "," in answer:
        violations.append("the answer must not contain commas")
    sentence = _EN_SENTENCE_RE.search(prompt)
    if sentence:
        relation = sentence.group(1).lower()
        expected = int(sentence.group(2))
        count = _english_sentence_count(answer)
        ok = (
            count < expected
            if relation in {"less than", "fewer than", "under"}
            else count <= expected
            if relation in {"at most", "no more than"}
            else count == expected
            if relation == "exactly"
            else count >= expected
        )
        if not ok:
            violations.append(
                f"answer has {count} sentences, prompt requires {relation} {expected} sentences"
            )
    return violations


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
        elif "заголовк" in low:
            markdown_headings = len(re.findall(r"(?m)^\s*#{1,6}\s+.+$", answer))
            if markdown_headings != expected:
                violations.append(
                    f"оформи ровно {expected} раздела markdown-заголовками (##), "
                    "а не просто жирным текстом"
                )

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
        assert_lines = re.findall(r"(?m)^\s*assert\b.*$", code_body)
        found = len(assert_lines)
        if found < expected:
            violations.append(f"нужно {expected} примеров assert в блоке кода, найдено {found}")
        elif any(re.search(r"\b(?:all|any)\s*\(|\bfor\b", line) for line in assert_lines):
            violations.append(
                f"каждый из {expected} примеров assert должен быть отдельным простым "
                "assert без all()/any(), генераторов и циклов"
            )

    if any(token in low for token in ("оставь", "плейсхолдер", "placeholder", "не придумывай")):
        placeholders = list(dict.fromkeys(re.findall(r"\[[А-ЯA-Z][^\]]{1,40}\]", prompt)))
        missing = [item for item in placeholders if item not in answer]
        if missing:
            violations.append("не хватает обязательных плейсхолдеров: " + ", ".join(missing))

    key_changes = re.search(
        r"(?:назови|перечисли|приведи|выдели|укажи)\s+(?:ровно\s+)?(\d+)\s+ключев\w*\s+изменени",
        low,
    )
    if key_changes:
        expected = int(key_changes.group(1))
        main = re.split(
            r"(?im)^\s*(?:\*\*|#+)?\s*(?:источники|sources)\b.*$",
            answer,
            maxsplit=1,
        )[0]
        numbered = re.findall(r"(?m)^(\d+)[.)]\s+", main)
        if numbered and len(numbered) != expected:
            violations.append(
                f"нумерованных пунктов {len(numbered)}, а требуется ровно {expected} "
                "ключевых изменения"
            )
        peps = sorted({int(value) for value in re.findall(r"\bPEP\s*(\d+)", main, re.IGNORECASE)})
        if len(peps) > expected:
            listed = ", ".join(f"PEP {value}" for value in peps)
            violations.append(
                f"в ответе упомянуто {len(peps)} PEP ({listed}), а требуется ровно "
                f"{expected} ключевых изменения: один пункт — один PEP, без дополнительных"
            )
        if "python" in low:
            versions = Counter(re.findall(r"\b3\.(\d+)\b", answer))
            if versions:
                primary = versions.most_common(1)[0][0]
                others = sorted(set(versions) - {primary}, key=int)
                if others:
                    shown = ", ".join(f"3.{item}" for item in others)
                    violations.append(
                        f"не упоминай другие ветки Python ({shown}) — оставь только "
                        "запрошенную последнюю стабильную версию"
                    )

    if re.search(r"\bдай\s+ссылк|\bссылк\w*\s+на\s+использованн", low) and not re.search(
        r"https?://\S+", answer
    ):
        violations.append("нужны ссылки на использованные страницы (https://...)")

    if ("не удалось открыть" in low or "если не удалось открыть" in low) and not re.search(
        r"открыл|открыт|доступ|загруж|успешно|не удалось|не получилось|ошибк",
        answer.lower(),
    ):
        violations.append(
            "одной фразой подтверди, что источники открылись, или честно скажи, "
            "что источник не удалось открыть"
        )
    violations.extend(_english_constraint_violations(prompt, answer))
    return violations


def constraint_reminder(prompt: str) -> str:
    """Return a compact checklist of explicit formatting constraints in ``prompt``.

    Used right before the final answer so the model re-checks counts and format
    after all tool work instead of relying on the original question far back in
    the context. Empty string when the prompt has no explicit constraints we can
    verify deterministically.
    """
    if not prompt:
        return ""
    low = prompt.lower()
    lines: list[str] = []
    bounds = _word_bounds(prompt)
    if bounds is not None:
        lower, upper = bounds
        if lower == upper:
            lines.append(f"объём: ровно {lower} слов")
        elif upper >= 10**8:
            lines.append(f"объём: не менее {lower} слов")
        elif lower == 0:
            lines.append(f"объём: не более {upper} слов")
        else:
            lines.append(f"объём: {lower}–{upper} слов")
    sections = re.search(r"ровно\s+(\d+)\s+раздел", low)
    if sections:
        lines.append(
            f"разделы: ровно {int(sections.group(1))} markdown-заголовка (##), не жирным текстом"
        )
    if re.search(r"одн\w*\s+блок", low) and ("python" in low or "код" in low):
        lines.append("код: ровно один блок ```python")
    asserts = re.search(r"(\d+)\s+(?:пример\w*\s+)?assert", low)
    if asserts is None:
        asserts = re.search(r"assert\w*\s*[:\-—]?\s*(\d+)", low)
    if asserts:
        lines.append(
            f"assert: {int(asserts.group(1))} отдельных простых assert без all()/any()/циклов"
        )
    key_changes = re.search(
        r"(?:назови|перечисли|приведи|выдели|укажи)\s+(?:ровно\s+)?(\d+)\s+ключев\w*\s+изменени",
        low,
    )
    if key_changes:
        lines.append(
            f"изменения: ровно {int(key_changes.group(1))} пункта, один пункт — один факт/PEP"
        )
    if any(token in low for token in ("оставь", "сохрани", "placeholder", "не придумывай")):
        placeholders = list(dict.fromkeys(re.findall(r"\[[А-ЯA-Z][^\]]{1,40}\]", prompt)))
        if placeholders:
            lines.append("плейсхолдеры: " + ", ".join(placeholders))
    if re.search(r"\bдай\s+ссылк|\bссылки\s+на\s+использован", low):
        lines.append("ссылки: только реальные URL из результатов инструментов")
    if _EN_UPPER_RE.search(prompt):
        lines.append("all English letters must be uppercase (years too: 1980S, not 1980s)")
    elif _EN_LOWER_RE.search(prompt):
        lines.append("all English letters must be lowercase (no capital letters)")
    if _EN_NO_COMMA_RE.search(prompt):
        lines.append("no commas anywhere in the answer")
    sentence = _EN_SENTENCE_RE.search(prompt)
    if sentence:
        lines.append(f"sentences: {sentence.group(1).lower()} {sentence.group(2)}")
    if not lines:
        return ""
    return "Перед финальным ответом проверь явные ограничения пользователя:\n- " + "\n- ".join(
        lines
    )
