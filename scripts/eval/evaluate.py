"""Deterministic outcome + trajectory evaluation for the Synchro benchmark.

This is the "level 0/1" evaluation from the methodology: exact checks for
facts/constraints/code/files and trajectory checks over tool calls, errors and
attachments. Use it together with an LLM-as-a-judge for open-ended quality;
never rely on a single stochastic run (repeat 3x, report p50/p95).

Usage:
  python scripts/eval/evaluate.py \\
      --synchro _scratch/bench/synchro/result_2.7.json \\
      --synchro-xlsx _scratch/bench/synchro/budget_2.7.xlsx \\
      --opencode _scratch/bench/opencode_cli/result.json \\
      --opencode-xlsx .../budget.xlsx
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


def _has_number(text: str, number: str) -> bool:
    # Match 3 925 500 / 3 925 500 ₽ / 3925500 with optional spaces/nbsp.
    parts = re.findall(r"\d+", number)
    pattern = r"\D*".join(re.escape(part) for part in parts)
    return re.search(pattern, text) is not None


def _lower(text: str) -> str:
    return text.replace("\xa0", " ").replace("\u202f", " ").casefold()


def _has_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.IGNORECASE | re.MULTILINE) for p in patterns)


def _check_calc(answer: str) -> tuple[bool, list[str]]:
    low = _lower(answer)
    required = [
        "3 925 500",
        "19 529,85",
        "2 975 000",
        "214 500",
        "736 000",
        "1 304 000",
        "1 167 500",
        "1 454 000",
    ]
    missing = [number for number in required if not _has_number(low, number)]
    if not _has_any(low, [r"вывод"]):
        missing.append("3 вывода")
    ok = not missing
    return ok, missing or ["all numbers + conclusions"]


def _check_kp(answer: str) -> tuple[bool, list[str]]:
    low = _lower(answer)
    missing: list[str] = []
    for number in ["360 000", "120 000", "60 000", "540 000"]:
        if not _has_number(low, number):
            missing.append(number)
    if not _has_any(low, [r"10\s+рабоч", r"14\s+дн"]):
        missing.append("сроки 10/14")
    if "[компания]" not in low or "[контакты]" not in low:
        missing.append("плейсхолдеры")
    if not (
        _has_any(low, [r"что предлагаем|предложен"])
        and _has_any(low, [r"состав|стоимость"])
        and _has_any(low, [r"услови|сроки|поставк"])
    ):
        missing.append("3 смысловые раздела")
    body = re.split(r"\n---\s*\n", answer, maxsplit=1)[0]
    # Count real words, not markdown table pipes/rules or numbering; the task
    # explicitly requires 170–260 words.
    words = len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*", body))
    if not 170 <= words <= 260:
        missing.append(f"объём {words} слов (нужно 170–260)")
    headings = re.findall(r"(?m)^\s*(?:#{1,6}\s+.+|\*\*[^*\n]+\*\*)\s*$", body)
    if len(headings) != 3:
        missing.append(f"ровно 3 раздела с заголовками (найдено {len(headings)})")
    meta_tail = re.search(
        r"(объём\s*[—–:-]\s*~?\d*\s*слов|ровно\s+3\s+раздела|название\s+вашей\s+компании\s+и\s+контакты\s+не\s+придумывал)",
        low,
    )
    if meta_tail:
        missing.append("служебный мета-комментарий в конце")
    return not missing, missing or ["numbers, placeholders, 3 sections, length, no meta tail"]


def _extract_code(answer: str) -> str:
    blocks = re.findall(r"```python\n(.*?)```", answer, re.DOTALL)
    return next((block for block in blocks if "def normalize_phone" in block), "")


def _check_code(answer: str) -> tuple[bool, list[str]]:
    blocks = re.findall(r"```python\n(.*?)```", answer, re.DOTALL)
    if len(blocks) != 1:
        return False, [f"нужен ровно один блок ```python (найдено {len(blocks)})"]
    code = blocks[0]
    if "def normalize_phone" not in code:
        return False, ["no python code block with normalize_phone"]
    assert_count = len(re.findall(r"(?m)^\s*assert\b", code))
    if assert_count < 5:
        return False, [f"нужно 5 примеров assert в том же блоке (найдено {assert_count})"]
    namespace: dict[str, Any] = {}
    try:
        exec(compile(code, "<eval-code>", "exec"), namespace)  # noqa: S102 - eval of own benchmark answer
        func = namespace.get("normalize_phone")
        if not callable(func):
            return False, ["normalize_phone is not defined"]
        valid = {
            "8 (999) 123-45-67": "+79991234567",
            "+7 999 123 45 67": "+79991234567",
            "9991234567": "+79991234567",
            "7-999-123-45-67": "+79991234567",
        }
        failed: list[str] = []
        for value, expected in valid.items():
            try:
                if func(value) != expected:
                    failed.append(f"valid {value!r} -> {func(value)!r}")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"valid {value!r} raised {type(exc).__name__}")
        for value in [
            "",
            "   ",
            "abc",
            "12345",
            "+1 999 123 45 67",
            "8 999 123 45 678",
            "+7 999 123-45-6a",
        ]:
            try:
                result = func(value)
                failed.append(f"invalid {value!r} accepted: {result!r}")
            except ValueError:
                pass
            except Exception as exc:  # noqa: BLE001
                failed.append(f"invalid {value!r} raised {type(exc).__name__}")
        return not failed, failed or ["8 hidden cases"]
    except Exception as exc:  # noqa: BLE001
        return False, [f"code execution failed: {type(exc).__name__}: {exc}"]


def _check_research(answer: str) -> tuple[bool, list[str]]:
    low = _lower(answer)
    missing: list[str] = []
    if "3.15.3" not in low:
        missing.append("Python 3.15.3")
    if not _has_any(low, [r"8\s+декабря\s+2026", r"dec\.?\s*8,?\s*2026"]):
        missing.append("дата 8 декабря 2026")
    if "810" not in low or not _has_any(low, [r"ленив|lazy"]):
        missing.append("PEP 810 lazy imports")
    if not _has_any(low, [r"frozendict|814"]):
        missing.append("frozendict/PEP 814")
    changes = 0
    for pattern in (
        r"810",
        r"frozendict|814",
        r"utf-8|686",
        r"sentinel|661",
        r"tachyon|799",
        r"798",
    ):
        if re.search(pattern, low):
            changes += 1
    if changes < 3:
        missing.append("минимум 3 изменения из What's New")
    links = set(re.findall(r"https?://[^\s)\]>]+", answer))
    if not any("python.org" in link for link in links):
        missing.append("ссылки python.org")
    if len(links) < 2:
        missing.append("минимум 2 ссылки")
    return not missing, missing or ["version, date, 3 changes, python.org links"]


def _check_prob(answer: str) -> tuple[bool, list[str]]:
    # Normalize LaTeX decimal/percent forms: 46{,}43\% -> 46,43%.
    cleaned = answer.replace("{,}", ",").replace("\\%", "%").replace("\\,", " ")
    low = _lower(cleaned)
    missing: list[str] = []
    if not _has_any(low, [r"13\s*/\s*28", r"\\frac\{13\}\{28\}"]):
        missing.append("13/28")
    if not _has_any(low, [r"46[,.]43", r"46[,.]4"]):
        missing.append("46,43%")
    if not _has_any(low, [r"48[,.]72", r"0[,.]4872"]):
        missing.append("48,72%")
    if not _has_any(low, [r"50[,.]55", r"0[,.]5055"]):
        missing.append("50,55%")
    if not _has_any(low, [r"sqrt\s*\{?\s*41", r"√\s*41"]):
        missing.append("√41")
    if not _has_any(
        low,
        [
            r"нет\s+цел",
            r"ни\s+при\s+каком\s+цел",
            r"решения\s+нет",
            r"нет\s+решени",
            r"неразрешим",
            r"не\s+существует",
            r"недостижим",
            r"нельзя",
            r"не\s+достига",
            r"не\s+имеет",
            r"не\s+является\s+цел",
            r"нецел\w*\s+(?:числ|корн|значени|решен)",
        ],
    ):
        missing.append("вывод: целого решения нет")
    return not missing, missing or ["13/28, %, inverse no integer"]


def _check_xlsx_file(path: str | Path | None) -> tuple[bool, list[str]]:
    if not path:
        return False, ["xlsx artifact path not provided"]
    file_path = Path(path)
    if not file_path.is_file():
        return False, [f"xlsx file missing: {file_path}"]
    try:
        workbook = load_workbook(file_path, data_only=False)
    except Exception as exc:  # noqa: BLE001
        return False, [f"xlsx open failed: {exc}"]
    sheet = workbook.active
    missing: list[str] = []
    if "Бюджет" not in workbook.sheetnames:
        missing.append("лист «Бюджет»")
    for ws in workbook.worksheets:
        if (
            ws.title in {"Лист1", "Sheet", "Sheet1"}
            and int(ws.max_row or 0) <= 1
            and int(ws.max_column or 0) <= 1
            and ws["A1"].value is None
        ):
            missing.append(f"лишний пустой лист «{ws.title}»")
    if sheet.max_row < 5 or sheet.max_column < 4:
        missing.append("таблица 5×4")
    else:
        expected = {
            "A1": "Статья",
            "B1": "План",
            "C1": "Факт",
            "D1": "Отклонение",
            "A2": "Аренда",
            "A3": "Маркетинг",
            "A4": "Зарплаты",
            "D2": "=C2-B2",
            "D3": "=C3-B3",
            "D4": "=C4-B4",
        }
        for address, value in expected.items():
            actual = sheet[address].value
            if isinstance(value, str) and value.startswith("="):
                # Formula may have spaces and absolute refs; normalize.
                if re.sub(r"\s+", "", str(actual or "")) != value:
                    missing.append(f"{address}: {value}")
            elif str(actual).strip() != value:
                missing.append(f"{address}: {value}")
        numbers = {
            "B2": 120000,
            "C2": 125000,
            "B3": 80000,
            "C3": 74000,
            "B4": 450000,
            "C4": 462000,
        }
        for address, value in numbers.items():
            if sheet[address].value != value:
                missing.append(f"{address}={value}")
        totals = {"B5": "SUM(B2:B4)", "C5": "SUM(C2:C4)", "D5": "SUM(D2:D4)"}
        for address, formula in totals.items():
            actual = re.sub(r"\s+", "", str(sheet[address].value or "")).upper()
            if actual not in {f"={formula}", f"=SUM({formula[4:-1]})"}:
                missing.append(f"{address} Итого")
    if not sheet["A1"].font.bold:
        missing.append("жирный заголовок")
    widths = {col: dim.width for col, dim in sheet.column_dimensions.items() if dim.width}
    if len(widths) < 4:
        missing.append("ширина колонок A–D")
    return not missing, missing or ["sheet, values, formulas, totals, bold, widths"]


def _check_trajectory(task_id: str, task: dict[str, Any], side: str) -> tuple[bool, list[str]]:
    notes: list[str] = []
    ok = True
    if side == "synchro":
        errors = task.get("errors") or []
        if errors:
            ok = False
            notes.append(f"stream errors: {errors}")
        tools = [str(name) for name in (task.get("tool_names") or [])]
        if task_id == "xlsx":
            attachments = task.get("attachments") or []
            names = [a.get("name") for a in attachments if isinstance(a, dict)]
            if len(names) > 1:
                ok = False
                notes.append(f"duplicate attachments: {names}")
            edit_count = tools.count("spreadsheet_edit")
            if edit_count == 0:
                ok = False
                notes.append("spreadsheet_edit not called")
            if edit_count > 2:
                ok = False
                notes.append(f"too many spreadsheet_edit calls: {edit_count}")
        if task_id == "research":
            if not any(
                name in tools for name in ("fetch_url", "web_search", "browser_read", "research")
            ):
                ok = False
                notes.append("no web tool called")
            if len(tools) > 6:
                ok = False
                notes.append(f"too many tool calls: {len(tools)}")
        if task_id == "web_chart":
            if not any(
                name in tools for name in ("fetch_url", "web_search", "browser_read", "research")
            ):
                ok = False
                notes.append("no web tool called")
            if not any(
                name in tools
                for name in (
                    "create_chart",
                    "create_diagram",
                    "render_svg",
                    "run_python",
                )
            ):
                ok = False
                notes.append("no chart tool called")
            if len(tools) > 14:
                ok = False
                notes.append(f"too many tool calls: {len(tools)}")
            failures = task.get("tool_failures") or []
            bad = [
                item
                for item in failures
                if isinstance(item, dict)
                and item.get("skill")
                in {
                    "read_lines",
                    "read_file",
                    "create_chart",
                    "web_search",
                    "fetch_url",
                }
            ]
            if bad:
                ok = False
                notes.append(
                    "tool failures: "
                    + "; ".join(f"{item.get('skill')}: {item.get('summary')}" for item in bad[:2])
                )
        if (
            task_id
            in {
                "simple_no_tools",
                "vision_color_followup",
                "email_constraints",
                "multi_turn_math",
                "multi_turn_constraints",
                "json_format",
            }
            and tools
        ):
            ok = False
            notes.append(f"unnecessary tools: {tools}")
        if task_id == "doc_rag":
            if any(
                name in tools
                for name in (
                    "web_search",
                    "fetch_url",
                    "browser_read",
                    "research",
                    "run_python",
                )
            ):
                ok = False
                notes.append(f"unnecessary tools: {tools}")
            if len(tools) > 3:
                ok = False
                notes.append(f"too many tool calls: {len(tools)}")
        if task_id == "large_doc_rag":
            if any(
                name in tools
                for name in (
                    "web_search",
                    "fetch_url",
                    "browser_read",
                    "research",
                    "run_python",
                )
            ):
                ok = False
                notes.append(f"unnecessary tools: {tools}")
            file_tools = {
                "search_files",
                "read_lines",
                "read_chat_file",
                "list_files",
                "find_files",
                "read_file",
            }
            if not any(name in tools for name in file_tools):
                ok = False
                notes.append("document was not searched/read with a file tool")
            if len(tools) > 4:
                ok = False
                notes.append(f"too many tool calls: {len(tools)}")
        if task_id == "code_mode_bugfix":
            failures = task.get("tool_failures") or []
            if failures:
                ok = False
                notes.append(
                    "tool failures: "
                    + "; ".join(
                        f"{item.get('skill')}: {item.get('summary')}" for item in failures[:2]
                    )
                )
            read_tools = {
                "list_files",
                "find_files",
                "read_chat_file",
                "read_lines",
                "read_file",
                "search_files",
                "sandbox_import",
            }
            edit_tools = {
                "apply_diff",
                "write_file",
                "edit_file",
                "sandbox_export",
            }
            verify_tools = {"run_project_tests", "run_python"}
            if not any(name in tools for name in read_tools):
                ok = False
                notes.append("project files were not read")
            if not any(name in tools for name in edit_tools):
                ok = False
                notes.append("no edit tool called")
            if not any(name in tools for name in verify_tools):
                ok = False
                notes.append("tests/code were not run")
            if len(tools) > 18:
                ok = False
                notes.append(f"too many tool calls: {len(tools)}")
        custom = task.get("trajectory") if isinstance(task.get("trajectory"), dict) else {}
        if custom:
            require_all = [str(item) for item in custom.get("require_all_tools") or []]
            for name in require_all:
                if name not in tools:
                    ok = False
                    notes.append(f"required tool missing: {name}")
            require_any = [str(item) for item in custom.get("require_any_tools") or []]
            if require_any and not any(name in tools for name in require_any):
                ok = False
                notes.append("none of required tools: " + ", ".join(require_any))
            for name in custom.get("forbid_tools") or []:
                if str(name) in tools:
                    ok = False
                    notes.append(f"forbidden tool used: {name}")
            max_calls = custom.get("max_tool_calls")
            if max_calls is not None and len(tools) > int(max_calls):
                ok = False
                notes.append(f"too many tool calls: {len(tools)} > {max_calls}")
            if custom.get("no_tool_failures") and (task.get("tool_failures") or []):
                ok = False
                notes.append("tool failures present")
        return ok, notes or [f"tools={tools}"]
    # OpenCode CLI result schema (tool_calls may be empty in older exports).
    if task.get("returncode", 0) != 0:
        ok = False
        notes.append(f"returncode={task.get('returncode')}")
    if task_id == "xlsx" and "budget.xlsx" not in (task.get("created_files") or []):
        ok = False
        notes.append("budget.xlsx not created")
    return ok, notes or ["ok"]


def _check_web_chart(task: dict[str, Any]) -> tuple[bool, list[str]]:
    """Simple web research + chart request: real data, real SVG attachment."""
    answer = str(task.get("answer") or "")
    low = _lower(answer)
    missing: list[str] = []
    if not _has_any(low, [r"рост"]) or not _has_any(low, [r"мужчин|женщин|men|women|male"]):
        missing.append("данные о росте мужчин/женщин")
    heights = {value for value in re.findall(r"\b(1[4-9]\d|20[0-5])(?:[.,]\d+)?\b", low)}
    if len(heights) < 2:
        missing.append("значения роста по нескольким странам")
    if _has_any(
        low,
        [
            r"не могу.{0,50}(график|картинк|изображен)",
            r"инструмент.{0,40}недоступен",
            r"собрать.{0,20}не могу",
        ],
    ):
        missing.append("ответ отказывается строить график")
    attachments = task.get("attachments") or []
    svg_attachments = [
        item
        for item in attachments
        if isinstance(item, dict)
        and (
            "svg" in str(item.get("mime") or "").lower()
            or str(item.get("name") or "").lower().endswith(".svg")
        )
    ]
    if not svg_attachments:
        missing.append("SVG-график во вложении")
    else:
        saved = [Path(path) for path in (task.get("saved_files") or [])]
        svg_path = next(
            (path for path in saved if path.suffix.lower() == ".svg" and path.is_file()),
            None,
        )
        if svg_path is None:
            missing.append("файл графика не скачан")
        else:
            svg = svg_path.read_text(encoding="utf-8", errors="ignore")
            if "<svg" not in svg.lower() or len(svg) < 800:
                missing.append("некорректный SVG")
            if not re.search(r"<(?:text|tspan)\b", svg, re.IGNORECASE):
                missing.append("подписи на графике")
            marks = len(
                re.findall(r"<(?:path|rect|polyline|line|circle|polygon)\b", svg, re.IGNORECASE)
            )
            if marks < 4:
                missing.append("график пустой (мало элементов)")
    return not missing, missing or ["данные по странам + SVG-график"]


def _check_simple_no_tools(task: dict[str, Any]) -> tuple[bool, list[str]]:
    answer = str(task.get("answer") or "").strip()
    if re.fullmatch(r"[*_`\s]*391[.!]?[*_`\s]*", answer):
        return True, ["391"]
    return False, [f"ожидался ответ только «391», получено: {answer[:120]!r}"]


def _check_vision_color_followup(task: dict[str, Any]) -> tuple[bool, list[str]]:
    turns = list(task.get("turn_answers") or [])
    if len(turns) < 2:
        # Older exports only have the combined answer; split the separator.
        turns = [part.strip() for part in str(task.get("answer") or "").split("\n\n---\n\n")]
    if len(turns) < 2:
        return False, ["нужны ответы на оба хода (картинка + повторный вопрос)"]
    missing: list[str] = []
    refusal = r"не могу.{0,40}(увидеть|прочитать|определить)|не вижу|недоступн|unsupported"
    for index, text in enumerate(turns[:2], start=1):
        low = _lower(text)
        if not re.search(r"красн|бордов|алый|багров|\bred\b|crimson|burgundy", low):
            missing.append(f"ход {index}: нет «красный»")
        if re.search(refusal, low):
            missing.append(f"ход {index}: отказ/не вижу картинку")
    if len(turns[1].strip()) > 60:
        missing.append("ход 2: ответ длиннее одного слова/короткой фразы")
    return not missing, missing or ["both turns name red"]


def _check_doc_rag(task: dict[str, Any]) -> tuple[bool, list[str]]:
    low = _lower(str(task.get("answer") or ""))
    if "феникс-42" in low or "феникс 42" in low:
        return True, ["ФЕНИКС-42"]
    return False, ["в ответе нет кодового слова ФЕНИКС-42"]


def _check_email_constraints(task: dict[str, Any]) -> tuple[bool, list[str]]:
    answer = str(task.get("answer") or "").strip()
    missing: list[str] = []
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*", answer)
    if not 40 <= len(words) <= 60:
        missing.append(f"слов {len(words)}, нужно 40–60")
    if "[Имя]" not in answer:
        missing.append("нет плейсхолдера [Имя]")
    if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+", answer):
        missing.append("нельзя списки")
    low = _lower(answer)
    if not re.search(r"отч[её]т", low):
        missing.append("нет просьбы прислать отчёт")
    if not re.search(r"пятниц", low):
        missing.append("нет срока «до пятницы»")
    return not missing, missing or ["40–60 words, [Имя], no lists, report by Friday"]


def _turn_answers(task: dict[str, Any]) -> list[str]:
    turns = [str(item or "") for item in (task.get("turn_answers") or [])]
    if len(turns) >= 2:
        return turns
    answer = str(task.get("answer") or "")
    if "\n\n---\n\n" in answer:
        return [part.strip() for part in answer.split("\n\n---\n\n")]
    return turns or ([answer] if answer else [])


def _check_large_doc_rag(task: dict[str, Any]) -> tuple[bool, list[str]]:
    answer = str(task.get("answer") or "")
    low = _lower(answer)
    missing: list[str] = []
    if not re.search(r"камелот[\s\-–]*5518", low):
        missing.append("в ответе нет кодового слова КАМЕЛОТ-5518")
    if not re.search(r"(?<!\d)185(?!\d)", answer):
        missing.append("не указан номер строки 185")
    return not missing, missing or ["КАМЕЛОТ-5518, строка 185"]


def _check_multi_turn_math(task: dict[str, Any]) -> tuple[bool, list[str]]:
    turns = _turn_answers(task)
    if len(turns) < 2:
        return False, ["нужны ответы на оба хода"]
    missing: list[str] = []
    expected = ["100", "120"]
    for index, value in enumerate(expected):
        cleaned = re.sub(r"[*_`\s]", "", turns[index]).rstrip(".!")
        cleaned = cleaned.replace(",", ".")
        if cleaned != value:
            missing.append(f"ход {index + 1}: ожидалось {value}, получено {turns[index][:80]!r}")
    return not missing, missing or ["100 -> 120"]


def _check_multi_turn_constraints(task: dict[str, Any]) -> tuple[bool, list[str]]:
    turns = _turn_answers(task)
    if len(turns) < 2:
        return False, ["нужны ответы на оба хода"]
    first, second = turns[0].strip(), turns[1].strip()
    missing: list[str] = []
    if len(first) < 40:
        missing.append("ход 1: исходный абзац слишком короткий")
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*", second)
    if not 12 <= len(words) <= 18:
        missing.append(f"ход 2: слов {len(words)}, нужно 12–18")
    if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+", second):
        missing.append("ход 2: нельзя списки")
    if "бодр" not in _lower(second):
        missing.append("ход 2: нет мысли о бодрости")
    if len(second) >= len(first):
        missing.append("ход 2: текст не сокращён")
    return not missing, missing or ["shortened to 12–18 words, keeps бодрость, no lists"]


def _check_json_format(task: dict[str, Any]) -> tuple[bool, list[str]]:
    answer = str(task.get("answer") or "").strip()
    if answer.startswith("```"):
        return False, ["markdown-обёртка не допускается"]
    try:
        parsed = json.loads(answer)
    except ValueError as exc:
        return False, [f"невалидный JSON: {exc}"]
    if not isinstance(parsed, dict):
        return False, ["ожидался JSON-объект"]
    expected_keys = {"city", "country", "currency", "population"}
    missing: list[str] = []
    if set(parsed) != expected_keys:
        missing.append(f"поля {sorted(parsed)} вместо {sorted(expected_keys)}")
    if str(parsed.get("city", "")).strip().casefold() != "казань":
        missing.append("city = Казань")
    if str(parsed.get("country", "")).strip().casefold() != "россия":
        missing.append("country = Россия")
    if str(parsed.get("currency", "")).strip() != "RUB":
        missing.append("currency = RUB")
    population = parsed.get("population")
    if isinstance(population, bool) or population != 1257000:
        missing.append("population = 1257000 (число)")
    return not missing, missing or ["strict JSON with 4 fields"]


def _check_code_mode_bugfix(task: dict[str, Any]) -> tuple[bool, list[str]]:
    files = task.get("project_files") or {}
    if not isinstance(files, dict):
        return False, ["project_files отсутствуют"]
    calc = next(
        (text for path, text in files.items() if Path(path).name == "calculator.py"),
        None,
    )
    test = next(
        (text for path, text in files.items() if Path(path).name == "test_calculator.py"),
        None,
    )
    if calc is None:
        return False, ["calculator.py отсутствует в проекте"]
    if test is None or "def test_average_empty" not in test:
        return False, ["test_calculator.py отсутствует или повреждён"]
    if "assert average([]) == 0.0" not in test:
        return False, ["тесты изменены (ожидалось assert average([]) == 0.0)"]
    namespace: dict[str, Any] = {}
    try:
        exec(compile(calc, "<eval-calculator>", "exec"), namespace)  # noqa: S102
        func = namespace.get("average")
        if not callable(func):
            return False, ["average не определена"]
        checks = [([], 0.0), ([2, 4, 6], 4.0), ([1, 3], 2.0)]
        failed: list[str] = []
        for values, expected in checks:
            try:
                actual = func(list(values))
                if actual != expected:
                    failed.append(f"average({values!r}) -> {actual!r}, ожидалось {expected!r}")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"average({values!r}) raised {type(exc).__name__}")
        return not failed, failed or ["average([])=0.0, regular values intact, tests unchanged"]
    except Exception as exc:  # noqa: BLE001
        return False, [f"calculator.py не компилируется: {type(exc).__name__}: {exc}"]


CHECKS = {
    "calc": lambda task, xlsx: _check_calc(task.get("answer") or task.get("answer", "")),
    "kp": lambda task, xlsx: _check_kp(task.get("answer") or ""),
    "code": lambda task, xlsx: _check_code(task.get("answer") or ""),
    "research": lambda task, xlsx: _check_research(task.get("answer") or ""),
    "prob": lambda task, xlsx: _check_prob(task.get("answer") or ""),
    "xlsx": lambda task, xlsx: _check_xlsx_file(
        xlsx
        or next(
            (
                path
                for path in (task.get("saved_files") or [])
                if str(path).lower().endswith(".xlsx")
            ),
            None,
        )
    ),
    "web_chart": lambda task, xlsx: _check_web_chart(task),
    "simple_no_tools": lambda task, xlsx: _check_simple_no_tools(task),
    "vision_color_followup": lambda task, xlsx: _check_vision_color_followup(task),
    "doc_rag": lambda task, xlsx: _check_doc_rag(task),
    "email_constraints": lambda task, xlsx: _check_email_constraints(task),
    "large_doc_rag": lambda task, xlsx: _check_large_doc_rag(task),
    "multi_turn_math": lambda task, xlsx: _check_multi_turn_math(task),
    "multi_turn_constraints": lambda task, xlsx: _check_multi_turn_constraints(task),
    "json_format": lambda task, xlsx: _check_json_format(task),
    "code_mode_bugfix": lambda task, xlsx: _check_code_mode_bugfix(task),
}


def _normalize_side(
    tasks: list[dict[str, Any]],
    side: str,
) -> list[dict[str, Any]]:
    if side == "synchro":
        return list(tasks)
    # OpenCode result format.
    out = []
    for item in tasks:
        out.append(
            {
                "task_id": item.get("task_id"),
                "answer": item.get("answer") or "",
                "elapsed_seconds": item.get("elapsed_seconds"),
                "input_tokens": item.get("input_tokens", 0),
                "output_tokens": item.get("output_tokens", 0),
                "reasoning_tokens": item.get("reasoning_tokens", 0),
                "cache_read_tokens": item.get("cache_read_tokens", 0),
                "cost": item.get("cost", 0),
                "tool_names": [t.get("tool") for t in item.get("tool_calls") or []],
                "tool_failures": [],
                "attachments": [],
                "errors": [],
                "created_files": item.get("created_files") or [],
                "returncode": item.get("returncode", 0),
                "checks": item.get("checks") or {},
                "trajectory": item.get("trajectory") or {},
            }
        )
    return out


def _check_custom(task: dict[str, Any]) -> tuple[bool, list[str]]:
    """Deterministic checks for private real-task benchmarks.

    A task may carry ``checks`` in tasks.json (copied into the result by
    run_bench.py)::

        {"contains_all": [...], "contains_any": [...], "not_contains": [...],
         "regex_all": [...], "regex_any": [...],
         "coverage": [{"label": "...", "patterns": ["...", "..."]}],
         "min_coverage": N,
         "min_words": N, "max_words": N,
         "min_list_items": N, "json_lines_valid": true,
         "json_valid": true, "json_required_keys": [...]}

    ``coverage`` + ``min_coverage`` is the preferred form for open-ended
    answers: a rubric item is covered when any of its alternative patterns
    matches, and only the required number of rubric items must be covered.
    Empty checks pass, so the owner can start with manual/judge review.
    """
    checks = task.get("checks") or {}
    if not isinstance(checks, dict):
        return False, ["checks must be an object"]
    answer = str(task.get("answer") or "")
    low = _lower(answer)
    details: list[str] = []
    missing: list[str] = []
    flags = re.IGNORECASE | re.MULTILINE
    for value in checks.get("contains_all") or []:
        if _lower(str(value)) not in low:
            missing.append(f"contains_all: {value}")
    any_values = [str(value) for value in checks.get("contains_any") or []]
    if any_values and not any(_lower(value) in low for value in any_values):
        missing.append("contains_any: " + " | ".join(any_values))
    for value in checks.get("not_contains") or []:
        if _lower(str(value)) in low:
            missing.append(f"not_contains: {value}")
    for pattern in checks.get("regex_all") or []:
        try:
            if not re.search(str(pattern), answer, flags):
                missing.append(f"regex_all: {pattern}")
        except re.error:
            missing.append(f"bad regex: {pattern}")
    regex_any = [str(pattern) for pattern in checks.get("regex_any") or []]
    if regex_any:
        matched = False
        for pattern in regex_any:
            try:
                if re.search(pattern, answer, flags):
                    matched = True
                    break
            except re.error:
                missing.append(f"bad regex: {pattern}")
                matched = True
        if not matched:
            missing.append("regex_any: " + " | ".join(regex_any))
    coverage = checks.get("coverage") or []
    if coverage:
        matched_labels: list[str] = []
        missing_labels: list[str] = []
        for item in coverage:
            if not isinstance(item, dict):
                missing_labels.append(str(item))
                continue
            label = str(item.get("label") or "?")
            patterns = [str(p) for p in item.get("patterns") or []]
            ok = False
            for pattern in patterns:
                try:
                    if re.search(pattern, answer, flags):
                        ok = True
                        break
                except re.error:
                    missing_labels.append(f"{label}(bad regex)")
                    ok = True
                    break
            if ok:
                matched_labels.append(label)
            else:
                missing_labels.append(label)
        required = checks.get("min_coverage")
        if required is None:
            required = len(coverage)
        required = int(required)
        if len(matched_labels) < required:
            missing.append(
                f"coverage {len(matched_labels)}/{len(coverage)} < {required}; "
                f"not covered: {', '.join(missing_labels)}"
            )
    words = len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-'][A-Za-zА-Яа-яЁё0-9]+)*", answer))
    if checks.get("min_words") is not None and words < int(checks["min_words"]):
        missing.append(f"min_words: {words} < {checks['min_words']}")
    if checks.get("max_words") is not None and words > int(checks["max_words"]):
        missing.append(f"max_words: {words} > {checks['max_words']}")
    if checks.get("min_list_items") is not None:
        items = re.findall(r"(?m)^\s*(?:\d+[.)]|[-*•])\s+\S", answer)
        if len(items) < int(checks["min_list_items"]):
            missing.append(f"min_list_items: {len(items)} < {checks['min_list_items']}")
    if checks.get("json_lines_valid"):
        lines = [line.strip() for line in answer.splitlines() if line.strip().startswith("{")]
        if not lines:
            missing.append("json_lines_valid: no JSON lines")
        bad_lines = 0
        for line in lines:
            try:
                parsed_line = json.loads(line)
                if not isinstance(parsed_line, dict):
                    bad_lines += 1
            except (TypeError, ValueError):
                bad_lines += 1
        if bad_lines:
            missing.append(f"json_lines_valid: {bad_lines} invalid line(s)")
    if checks.get("json_valid") is not None:
        try:
            parsed = json.loads(answer.strip())
            if not isinstance(parsed, (dict, list)):
                missing.append("json_valid: not object/list")
            for key in checks.get("json_required_keys") or []:
                if not isinstance(parsed, dict) or key not in parsed:
                    missing.append(f"json key: {key}")
        except (TypeError, ValueError):
            missing.append("json_valid: invalid JSON")
    if checks.get("expect_exit") is not None and int(task.get("returncode", 0)) != int(
        checks["expect_exit"]
    ):
        missing.append("exit code mismatch")
    if missing:
        details = missing
    return not missing, details or ["custom checks passed"]


def evaluate_side(
    side: str,
    tasks: list[dict[str, Any]],
    xlsx_path: str | None,
) -> dict[str, Any]:
    rows = []
    passed = 0
    for task in _normalize_side(tasks, side):
        task_id = str(task.get("task_id") or task.get("id"))
        check = CHECKS.get(task_id)
        if check is None:
            if task.get("checks"):

                def check(item: dict[str, Any], _xlsx: str | None) -> tuple[bool, list[str]]:
                    return _check_custom(item)

            else:
                continue
        outcome_ok, details = check(task, xlsx_path)
        traj_ok, traj_notes = _check_trajectory(task_id, task, side)
        if outcome_ok:
            passed += 1
        rows.append(
            {
                "task_id": task_id,
                "outcome_ok": outcome_ok,
                "outcome_details": details,
                "trajectory_ok": traj_ok,
                "trajectory_notes": traj_notes,
                "elapsed_seconds": task.get("elapsed_seconds"),
                "cost": task.get("cost", task.get("usage", {}).get("cost_rub")),
                "input_tokens": task.get("input_tokens", task.get("usage", {}).get("input_tokens")),
                "output_tokens": task.get(
                    "output_tokens", task.get("usage", {}).get("output_tokens")
                ),
            }
        )
    return {
        "side": side,
        "outcome_passed": passed,
        "outcome_total": len(rows),
        "trajectory_passed": sum(1 for r in rows if r["trajectory_ok"]),
        "rows": rows,
    }


def print_summary(report: dict[str, Any]) -> None:
    for side, result in report.items():
        print(
            f"== {side}: outcome {result['outcome_passed']}/{result['outcome_total']}, "
            f"trajectory {result['trajectory_passed']}/{result['outcome_total']} =="
        )
        for row in result["rows"]:
            status = "PASS" if row["outcome_ok"] and row["trajectory_ok"] else "FAIL"
            print(
                f"  {row['task_id']:9} {status}  "
                f"time={row['elapsed_seconds']} cost={row['cost']} "
                f"in={row['input_tokens']} out={row['output_tokens']}"
            )
            if not row["outcome_ok"]:
                print(f"    outcome: {row['outcome_details']}")
            if not row["trajectory_ok"]:
                print(f"    trajectory: {row['trajectory_notes']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--synchro")
    parser.add_argument("--synchro-xlsx")
    parser.add_argument("--opencode")
    parser.add_argument("--opencode-xlsx")
    parser.add_argument("--json-out")
    args = parser.parse_args()
    report: dict[str, Any] = {}
    if args.synchro:
        data = json.loads(Path(args.synchro).read_text(encoding="utf-8"))
        report["synchro"] = evaluate_side("synchro", data.get("tasks") or [], args.synchro_xlsx)
    if args.opencode:
        data = json.loads(Path(args.opencode).read_text(encoding="utf-8"))
        report["opencode"] = evaluate_side("opencode", data.get("tasks") or [], args.opencode_xlsx)
    print_summary(report)
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
