"""Safe spreadsheet parsing and editing for the table viewer and skills.

This module is pure and has no database/network access. It is used directly by
unit tests and as a subprocess entry point (``python -m app.services.spreadsheet``)
so untrusted workbooks (XLSX zips) are parsed/edited in a separate interpreter
with timeout and resource limits.

Security rules:
- macros/VBA are never executed or written (``.xlsm``/``.xlsb`` rejected,
  ``vbaProject.bin`` inside a workbook is rejected, ``keep_vba=False``);
- formulas are stored as text only; simple formulas get an approximate preview
  value from the bounded pure-Python evaluator in ``sheet_formulas.py`` (never
  eval/exec or external libraries);
- external links are not resolved (and dropped on edit with ``keep_links=False``);
- no network access, no shell, no arbitrary paths beyond the caller-provided
  temporary file.
"""

from __future__ import annotations

import copy
import csv
import difflib
import hashlib
import json
import math
import re
import sys
import zipfile
from datetime import date, datetime, time
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from app.services.sheet_formulas import evaluate_sheet_formulas

# --- limits (mirrored in docs/06-contracts/step-3.5.1-tables-design.md) --------

SHEET_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB input
SHEET_MAX_OUTPUT_BYTES = 15 * 1024 * 1024  # 15 MB edited workbook
SHEET_MAX_SHEETS = 20
SHEET_MAX_ROWS = 500
SHEET_MAX_COLS = 100
SHEET_MAX_CELLS = 20_000
# The model reads one sheet/range per spreadsheet_read call; 2000 cells was too
# small for wide 500-row ranges (10 sheets x 3800 rows were effectively hidden).
SHEET_READ_MAX_CELLS = 5_000
# The model can request a range of up to this many rows per call (viewer keeps
# its smaller 500-row default; large 3800-row sheets are read in 2 calls).
SHEET_READ_MAX_ROWS = 2_000
SHEET_MAX_COMMENT_CHARS = 500
SHEET_MAX_CELL_VALUE_CHARS = 2_000
SHEET_MAX_MERGED = 1_000
SHEET_ZIP_MAX_ENTRIES = 2_000
SHEET_ZIP_MAX_UNCOMPRESSED = 200 * 1024 * 1024
SHEET_ZIP_MAX_RATIO = 100.0

SHEET_EDIT_MAX_OPS = 50
SHEET_EDIT_MAX_ROWS = 10_000
SHEET_EDIT_MAX_COLS = 200
SHEET_EDIT_MAX_SHEETS = 20
SHEET_EDIT_MAX_VALUE_CHARS = 32_767  # Excel's per-cell text limit
SHEET_EDIT_MAX_FORMULA_CHARS = 8_192
SHEET_EDIT_MAX_MERGE_CELLS = 1_000
SHEET_EDIT_MAX_STYLE_CELLS = 1_000
SHEET_EDIT_MAX_WIDTH = 255.0
SHEET_SHEET_NAME_MAX = 31

EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_COLS = 16_384

SHEET_VIEWER_EXTENSIONS = frozenset({".xlsx", ".csv"})
SHEET_EDIT_EXTENSIONS = frozenset({".xlsx"})
SHEET_MACRO_EXTENSIONS = frozenset({".xlsm", ".xlsb", ".xls"})
SHEET_DEFAULT_SHEET_TITLE = "Лист1"
SHEET_DEFAULT_FILENAME = "таблица.xlsx"

_CELL_RE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
_RANGE_RE = re.compile(r"^([A-Z]{1,3}[1-9][0-9]{0,6}):([A-Z]{1,3}[1-9][0-9]{0,6})$")
_COLUMN_RE = re.compile(r"^[A-Z]{1,3}$")
_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
_FORBIDDEN_SHEET_CHARS = set("[]:*?/\\")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_EXTERNAL_LINK_RE = re.compile(r"\[[^\]]+\]")
_DANGEROUS_FORMULA_RE = re.compile(r"\b(?:WEBSERVICE|RTD|DDE)\s*\(", re.IGNORECASE)
_ALIGNS = frozenset({"left", "center", "right", "justify"})
# Models occasionally emit homoglyph/typo keys in operation dicts (e.g.
# "nameе" with Cyrillic е, "formula=", "sheet "); normalize keys instead of
# failing the whole edit and forcing another model round.
_KEY_HOMOGLYPHS = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "у": "y",
        "х": "x",
        "к": "k",
        "м": "m",
        "т": "t",
        "н": "h",
        "в": "b",
    }
)


_OP_KNOWN_KEYS = (
    "op",
    "type",
    "sheet",
    "cell",
    "address",
    "value",
    "formula",
    "range",
    "bold",
    "italic",
    "fill",
    "font_color",
    "number_format",
    "align",
    "name",
    "width",
    "column",
    "col",
)


_OP_KEY_ALIASES = {
    "new_name": "name",
    "newname": "name",
    "new": "name",
    "rename_to": "name",
    "rename": "name",
    "to": "name",
    "title": "name",
    "old_name": "sheet",
    "oldname": "sheet",
    "old": "sheet",
    "from": "sheet",
    "old_sheet": "sheet",
    "current_sheet": "sheet",
    "source_sheet": "sheet",
}


def _canonical_op_key(raw: str) -> str:
    cleaned = raw.strip().translate(_KEY_HOMOGLYPHS).lower()
    parts = cleaned.split()
    token = (parts[0] if parts else cleaned).rstrip("=")
    token = _OP_KEY_ALIASES.get(token, token)
    if token in _OP_KNOWN_KEYS:
        return token
    close = difflib.get_close_matches(token, _OP_KNOWN_KEYS, n=1, cutoff=0.8)
    return close[0] if close else token


def _normalize_op_keys(op: dict[str, Any]) -> dict[str, Any]:
    """Repair harmless model typos in operation keys (whitespace/case/homoglyphs)."""
    normalized: dict[str, Any] = {}
    for key, value in op.items():
        if not isinstance(key, str):
            normalized[key] = value
            continue
        token = _canonical_op_key(key)
        if not token:
            continue
        if token not in normalized or normalized[token] in (None, ""):
            normalized[token] = value
    return normalized


def _coerce_sheet_text(value: Any) -> Any:
    """Unwrap occasional one-element list/dict values for sheet names."""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)) and len(value) == 1:
        return _coerce_sheet_text(value[0])
    if isinstance(value, dict):
        for key in ("name", "title", "value", "new_name", "sheet"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate
    return value


class SpreadsheetError(ValueError):
    """User-facing validation/format error (safe to show to the model/user)."""


class SpreadsheetTooLargeError(SpreadsheetError):
    """The input or resulting file exceeds the configured size limit."""


def column_letter(index: int) -> str:
    """1-based column number -> Excel letters (1 -> A, 27 -> AA)."""
    if index < 1:
        raise SpreadsheetError("номер столбца должен быть положительным")
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def column_index(letters: str) -> int:
    """Excel letters -> 1-based column number (A -> 1)."""
    if not _COLUMN_RE.match(letters or ""):
        raise SpreadsheetError(f"недопустимая буква столбца: {letters!r}")
    value = 0
    for char in letters:
        value = value * 26 + (ord(char) - 64)
    return value


def cell_address(row: int, col: int) -> str:
    return f"{column_letter(col)}{row}"


def parse_cell_address(address: Any) -> tuple[int, int]:
    """Parse A1 -> ``(row, col)`` with Excel bounds; raises on bad input."""
    if not isinstance(address, str):
        raise SpreadsheetError("адрес ячейки должен быть строкой")
    cleaned = address.strip().upper()
    match = _CELL_RE.match(cleaned)
    if not match:
        raise SpreadsheetError(f"недопустимый адрес ячейки: {address!r} (ожидается формат A1)")
    col = column_index(match.group(1))
    row = int(match.group(2))
    if row > EXCEL_MAX_ROWS or col > EXCEL_MAX_COLS:
        raise SpreadsheetError(f"адрес ячейки вне границ Excel: {address!r}")
    return row, col


def parse_range_address(value: Any) -> tuple[int, int, int, int]:
    """Parse ``A1:B2`` -> ``(min_row, min_col, max_row, max_col)``."""
    if not isinstance(value, str):
        raise SpreadsheetError("диапазон должен быть строкой")
    cleaned = value.strip().upper()
    match = _RANGE_RE.match(cleaned)
    if not match:
        raise SpreadsheetError(f"недопустимый диапазон: {value!r} (ожидается формат A1:B2)")
    row1, col1 = parse_cell_address(match.group(1))
    row2, col2 = parse_cell_address(match.group(2))
    if row1 > row2 or col1 > col2:
        raise SpreadsheetError(f"диапазон задан задом наперёд: {value!r}")
    return row1, col1, row2, col2


def parse_read_range(value: Any) -> tuple[int, int, int, int]:
    """Range for reading: accepts a single cell ``A1`` too."""
    if not isinstance(value, str):
        raise SpreadsheetError("диапазон должен быть строкой")
    cleaned = value.strip().upper()
    if _CELL_RE.match(cleaned):
        row, col = parse_cell_address(cleaned)
        return row, col, row, col
    return parse_range_address(cleaned)


def validate_sheet_name(name: Any) -> str:
    if not isinstance(name, str):
        raise SpreadsheetError("имя листа должно быть строкой")
    cleaned = name.strip()
    if not cleaned:
        raise SpreadsheetError("имя листа не может быть пустым")
    if len(cleaned) > SHEET_SHEET_NAME_MAX:
        raise SpreadsheetError(f"имя листа не длиннее {SHEET_SHEET_NAME_MAX} символов")
    if any(char in _FORBIDDEN_SHEET_CHARS for char in cleaned):
        raise SpreadsheetError("имя листа содержит недопустимые символы []:*?/\\")
    if _CONTROL_CHARS_RE.search(cleaned):
        raise SpreadsheetError("имя листа содержит управляющие символы")
    if cleaned.startswith("'") or cleaned.endswith("'"):
        raise SpreadsheetError("имя листа не может начинаться или заканчиваться апострофом")
    return cleaned


def sheet_extension(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def _require_file_size(size: int, name: str) -> None:
    if size > SHEET_MAX_FILE_BYTES:
        raise SpreadsheetTooLargeError(
            f"файл «{name}» слишком большой для работы с таблицей "
            f"(лимит {SHEET_MAX_FILE_BYTES // (1024 * 1024)} МБ)"
        )


def _check_xlsx_zip(data: bytes, *, label: str = "файл") -> None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > SHEET_ZIP_MAX_ENTRIES:
                raise SpreadsheetError(f"{label} содержит слишком много частей")
            total_uncompressed = sum(info.file_size for info in infos)
            total_compressed = sum(info.compress_size for info in infos)
            if total_uncompressed > SHEET_ZIP_MAX_UNCOMPRESSED:
                raise SpreadsheetError(f"{label} распаковывается сверх лимита размера")
            if total_compressed > 0 and total_uncompressed / total_compressed > SHEET_ZIP_MAX_RATIO:
                raise SpreadsheetError(f"{label} выглядит как zip-бомба")
            for info in infos:
                if Path(info.filename).name.lower() == "vbaproject.bin":
                    raise SpreadsheetError("макросы не поддерживаем")
    except zipfile.BadZipFile as exc:
        raise SpreadsheetError(f"{label} повреждён или не является книгой Excel") from exc


def _json_value(value: Any) -> tuple[Any, str]:
    """Convert an openpyxl cell value to JSON-safe data + viewer type."""
    if value is None:
        return None, "empty"
    if isinstance(value, bool):
        return value, "boolean"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return str(value), "string"
        return value, "number"
    if isinstance(value, datetime):
        return value.isoformat(), "date"
    if isinstance(value, (date, time)):
        return value.isoformat(), "date"
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")[:SHEET_MAX_CELL_VALUE_CHARS], "string"
    text = str(value)
    if len(text) > SHEET_MAX_CELL_VALUE_CHARS:
        text = text[:SHEET_MAX_CELL_VALUE_CHARS]
    return text, "string"


def _comment_text(cell: Any) -> str | None:
    comment = getattr(cell, "comment", None)
    if comment is None:
        return None
    text = getattr(comment, "text", None)
    if text is None:
        text = str(comment)
    cleaned = str(text).strip()
    if not cleaned:
        return None
    return cleaned[:SHEET_MAX_COMMENT_CHARS]


def _cell_style(cell: Any) -> dict[str, Any]:
    font = getattr(cell, "font", None)
    alignment = getattr(cell, "alignment", None)
    raw_format = getattr(cell, "number_format", None)
    number_format = None
    if isinstance(raw_format, str) and raw_format and raw_format != "General":
        number_format = raw_format[:100]
    align = getattr(alignment, "horizontal", None)
    if align not in _ALIGNS:
        align = None
    return {
        "bold": bool(getattr(font, "bold", False)),
        "italic": bool(getattr(font, "italic", False)),
        "align": align,
        "number_format": number_format,
    }


def _parse_xlsx(
    data: bytes,
    *,
    target_sheet: str | None = None,
    cell_range: str | None = None,
    max_sheets: int = SHEET_MAX_SHEETS,
    max_rows: int = SHEET_MAX_ROWS,
    max_cols: int = SHEET_MAX_COLS,
    max_cells: int = SHEET_MAX_CELLS,
) -> dict[str, Any]:
    from openpyxl import load_workbook

    _check_xlsx_zip(data, label="книга Excel")
    try:
        workbook = load_workbook(
            BytesIO(data),
            read_only=False,
            data_only=False,
            keep_vba=False,
            keep_links=False,
        )
    except SpreadsheetError:
        raise
    except Exception as exc:  # noqa: BLE001 - malformed workbook
        raise SpreadsheetError("не удалось разобрать книгу Excel") from exc

    requested_range = None
    if cell_range:
        requested_range = parse_read_range(cell_range)

    all_sheet_names = list(workbook.sheetnames)
    if target_sheet is not None:
        if target_sheet not in workbook.sheetnames:
            workbook.close()
            raise SpreadsheetError(f"лист не найден: {target_sheet}")
        worksheets = [workbook[target_sheet]]
        workbook_truncated = False
    else:
        worksheets = list(workbook.worksheets)
        workbook_truncated = len(worksheets) > max_sheets
        worksheets = worksheets[:max_sheets]

    sheets: list[dict[str, Any]] = []
    overall_truncated = workbook_truncated
    remaining_cells = max_cells
    try:
        for sheet in worksheets:
            sheet_payload, sheet_truncated = _parse_worksheet(
                sheet,
                requested_range=requested_range,
                max_rows=max_rows,
                max_cols=max_cols,
                max_cells=max(remaining_cells, 0),
            )
            sheets.append(sheet_payload)
            remaining_cells = max(0, remaining_cells - len(sheet_payload["cells"]))
            overall_truncated = overall_truncated or sheet_truncated
    finally:
        workbook.close()
    return {
        "format": "xlsx",
        "sheets": sheets,
        "sheet_names": all_sheet_names,
        "truncated": overall_truncated,
    }


def _worksheet_values(sheet: Any) -> dict[str, Any]:
    """Collect raw cell values of the whole sheet for formula evaluation."""
    values: dict[str, Any] = {}
    cell_store = getattr(sheet, "_cells", None)
    if isinstance(cell_store, dict):
        cells = cell_store.values()
    else:
        cells = (cell for row in sheet.iter_rows() for cell in row)
    for cell in cells:
        value = getattr(cell, "value", None)
        if value is None:
            continue
        coordinate = getattr(cell, "coordinate", None)
        if isinstance(coordinate, str) and coordinate:
            values[coordinate.upper()] = value
    return values


def _parse_worksheet(
    sheet: Any,
    *,
    requested_range: tuple[int, int, int, int] | None,
    max_rows: int,
    max_cols: int,
    max_cells: int,
) -> tuple[dict[str, Any], bool]:
    original_max_row = int(sheet.max_row or 0)
    original_max_col = int(sheet.max_column or 0)
    truncated = False

    if requested_range is not None:
        r0, c0, r1, c1 = requested_range
    else:
        r0, c0 = 1, 1
        r1, c1 = original_max_row, original_max_col

    if original_max_row <= 0 or original_max_col <= 0 or r1 < r0 or c1 < c0:
        return (
            {
                "name": sheet.title,
                "rows": 0,
                "cols": 0,
                "column_widths": {},
                "merged_ranges": [],
                "comments": [],
                "cells": [],
                "truncated": False,
            },
            False,
        )

    end_row = min(r1, r0 + max_rows - 1, original_max_row)
    end_col = min(c1, c0 + max_cols - 1, original_max_col)
    if end_row < r0 or end_col < c0:
        return (
            {
                "name": sheet.title,
                "rows": 0,
                "cols": 0,
                "column_widths": {},
                "merged_ranges": [],
                "comments": [],
                "cells": [],
                "truncated": False,
            },
            False,
        )
    if r1 > end_row or c1 > end_col or original_max_row > end_row or original_max_col > end_col:
        truncated = True

    rows = end_row - r0 + 1
    cols = end_col - c0 + 1

    column_widths: dict[str, float] = {}
    for col in range(c0, end_col + 1):
        letter = column_letter(col)
        if letter in sheet.column_dimensions:
            dim = sheet.column_dimensions[letter]
            width = getattr(dim, "width", None)
            if width is not None:
                try:
                    numeric = float(width)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(numeric) and numeric > 0:
                    column_widths[letter] = round(min(numeric, 255.0), 2)

    merged_ranges: list[str] = []
    try:
        for merged in sheet.merged_cells.ranges:
            if len(merged_ranges) >= SHEET_MAX_MERGED:
                truncated = True
                break
            merged_ranges.append(str(merged))
    except Exception:  # noqa: BLE001 - defensive for odd workbooks
        merged_ranges = []

    cells: list[dict[str, Any]] = []
    comments: list[dict[str, str]] = []
    raw_values = _worksheet_values(sheet)
    formula_results = evaluate_sheet_formulas(raw_values)
    stop = False
    for row_cells in sheet.iter_rows(min_row=r0, max_row=end_row, min_col=c0, max_col=end_col):
        for cell in row_cells:
            row_index = int(cell.row)
            col_index = int(cell.column)
            comment = _comment_text(cell)
            raw_value = cell.value
            data_type = getattr(cell, "data_type", "")
            is_formula = data_type == "f" or (
                isinstance(raw_value, str) and raw_value.startswith("=")
            )
            if is_formula:
                formula = str(raw_value)
                if not formula.startswith("="):
                    formula = f"={formula}"
                if len(formula) > SHEET_EDIT_MAX_FORMULA_CHARS:
                    formula = formula[:SHEET_EDIT_MAX_FORMULA_CHARS]
                value, cell_type = None, "formula"
            else:
                value, cell_type = _json_value(raw_value)
                if data_type == "e" and value is not None:
                    cell_type = "error"

            style = _cell_style(cell)
            has_style = bool(
                style["bold"] or style["italic"] or style["align"] or style["number_format"]
            )
            if cell_type == "empty" and comment is None and not has_style:
                continue
            if len(cells) >= max_cells:
                truncated = True
                stop = True
                break
            address = cell_address(row_index, col_index)
            if comment is not None:
                comments.append({"address": address, "text": comment})
            cell_payload: dict[str, Any] = {
                "address": address,
                "row": row_index,
                "col": col_index,
                "value": value,
                "formula": formula if is_formula else None,
                "type": cell_type,
                **style,
            }
            if is_formula:
                computed = formula_results.get(address)
                cell_payload["computed_value"] = (
                    computed.value if computed is not None and computed.status == "ok" else None
                )
                cell_payload["computed_status"] = (
                    computed.status if computed is not None else "unsupported"
                )
            cells.append(cell_payload)
        if stop:
            break

    return (
        {
            "name": sheet.title,
            "rows": rows,
            "cols": cols,
            "column_widths": column_widths,
            "merged_ranges": merged_ranges,
            "comments": comments,
            "cells": cells,
            "truncated": truncated,
        },
        truncated,
    )


def _decode_csv_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _detect_csv_delimiter(text: str) -> str:
    sample = text[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _parse_csv(
    data: bytes,
    filename: str,
    *,
    target_sheet: str | None = None,
    cell_range: str | None = None,
    max_rows: int = SHEET_MAX_ROWS,
    max_cols: int = SHEET_MAX_COLS,
    max_cells: int = SHEET_MAX_CELLS,
) -> dict[str, Any]:
    sheet_name = Path(filename or "CSV").stem[:SHEET_SHEET_NAME_MAX] or "CSV"
    if target_sheet is not None and target_sheet != sheet_name:
        raise SpreadsheetError(f"лист не найден: {target_sheet}")
    requested_range = parse_read_range(cell_range) if cell_range else None
    text = _decode_csv_bytes(data)
    delimiter = _detect_csv_delimiter(text)
    reader = csv.reader(StringIO(text), delimiter=delimiter)

    if requested_range is not None:
        r0, c0, r1, c1 = requested_range
        row_limit = min(r1, SHEET_EDIT_MAX_ROWS)
        start_row = r0
    else:
        r0, c0, r1, c1 = 1, 1, max_rows, max_cols
        row_limit = max_rows
        start_row = 1

    rows_data: list[list[str]] = []
    max_col_found = 0
    truncated = False
    for row_number, row in enumerate(reader, start=1):
        if row_number < start_row:
            continue
        if requested_range is not None:
            if row_number > row_limit:
                truncated = True
                break
        elif len(rows_data) >= max_rows:
            truncated = True
            break
        rows_data.append(row)
        max_col_found = max(max_col_found, len(row))
        if requested_range is None and max_col_found > max_cols:
            truncated = True
            break

    cells: list[dict[str, Any]] = []
    end_col = min(max_col_found, max_cols) if requested_range is None else min(max_col_found, c1)
    for offset, row in enumerate(rows_data):
        row_number = start_row + offset
        for col_number in range(c0, end_col + 1):
            index = col_number - 1
            raw = row[index] if index < len(row) else ""
            if raw == "":
                continue
            if len(cells) >= max_cells:
                truncated = True
                break
            value = raw[:SHEET_MAX_CELL_VALUE_CHARS]
            cells.append(
                {
                    "address": cell_address(row_number, col_number),
                    "row": row_number,
                    "col": col_number,
                    "value": value,
                    "formula": None,
                    "type": "string",
                    "bold": False,
                    "italic": False,
                    "align": None,
                    "number_format": None,
                }
            )
        if len(cells) >= max_cells:
            truncated = True
            break

    sheet_cols = 0
    if max_col_found:
        if requested_range is None:
            sheet_cols = end_col
        else:
            sheet_cols = max(0, end_col - c0 + 1)
    return {
        "format": "csv",
        "sheets": [
            {
                "name": sheet_name,
                "rows": len(rows_data),
                "cols": sheet_cols,
                "column_widths": {},
                "merged_ranges": [],
                "comments": [],
                "cells": cells,
                "truncated": truncated,
            }
        ],
        "sheet_names": [sheet_name],
        "truncated": truncated,
    }


def parse_sheet_bytes(
    data: bytes,
    filename: str,
    *,
    sheet: str | None = None,
    cell_range: str | None = None,
    max_sheets: int = SHEET_MAX_SHEETS,
    max_rows: int = SHEET_MAX_ROWS,
    max_cols: int = SHEET_MAX_COLS,
    max_cells: int = SHEET_MAX_CELLS,
) -> dict[str, Any]:
    """Parse an XLSX/CSV workbook into the viewer/read JSON structure."""
    ext = sheet_extension(filename)
    if ext in SHEET_MACRO_EXTENSIONS:
        if ext in {".xlsm", ".xlsb"}:
            raise SpreadsheetError("макросы не поддерживаем: формат с макросами не читается")
        raise SpreadsheetError("формат .xls не поддерживается — сохраните файл как .xlsx")
    if ext not in SHEET_VIEWER_EXTENSIONS:
        raise SpreadsheetError("поддерживаются только таблицы .xlsx и .csv")
    _require_file_size(len(data), filename)
    if ext == ".csv":
        return _parse_csv(
            data,
            filename,
            target_sheet=sheet,
            cell_range=cell_range,
            max_rows=max_rows,
            max_cols=max_cols,
            max_cells=max_cells,
        )
    return _parse_xlsx(
        data,
        target_sheet=sheet,
        cell_range=cell_range,
        max_sheets=max_sheets,
        max_rows=max_rows,
        max_cols=max_cols,
        max_cells=max_cells,
    )


# --- editing --------------------------------------------------------------------


def _normalize_hex_color(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise SpreadsheetError(f"{field} должен быть цветом в формате RRGGBB")
    cleaned = value.strip().lstrip("#").upper()
    if not _COLOR_RE.match(cleaned):
        raise SpreadsheetError(f"{field} должен быть цветом в формате RRGGBB")
    return cleaned


def _is_default_empty_sheet(workbook: Any) -> bool:
    """True for a fresh workbook's untouched default sheet."""
    if len(workbook.sheetnames) != 1:
        return False
    sheet = workbook.worksheets[0]
    if sheet.title not in {SHEET_DEFAULT_SHEET_TITLE, "Sheet"}:
        return False
    return (
        int(sheet.max_row or 0) <= 1
        and int(sheet.max_column or 0) <= 1
        and (sheet["A1"].value is None)
    )


def _resolve_sheet(
    workbook: Any,
    op: dict[str, Any],
    *,
    required: bool = False,
    new_workbook: bool = False,
) -> Any:
    name = op.get("sheet")
    if name is None:
        if required:
            raise SpreadsheetError("нужно указать имя листа (sheet)")
        active = workbook.active
        if active is not None:
            return active
        if workbook.worksheets:
            return workbook.worksheets[0]
        raise SpreadsheetError("в книге нет листов")
    if not isinstance(name, str) or not name.strip():
        raise SpreadsheetError("имя листа должно быть непустой строкой")
    cleaned = name.strip()
    if cleaned not in workbook.sheetnames:
        # Models often guess the openpyxl default "Sheet" for a newly created
        # workbook (ours is "Лист1") or an alias for the only sheet. With a
        # new single-sheet workbook (or a single-sheet existing book) the target
        # is unambiguous; for a new workbook we also adopt the requested title
        # so the resulting sheet is named as the user asked.
        if len(workbook.sheetnames) == 1:
            if new_workbook and _is_default_empty_sheet(workbook):
                validate_sheet_name(cleaned)
                workbook.worksheets[0].title = cleaned
            return workbook.worksheets[0]
        raise SpreadsheetError(f"лист не найден: {cleaned}")
    return workbook[cleaned]


def _op_cell(op: dict[str, Any]) -> tuple[int, int]:
    raw = op.get("cell", op.get("address"))
    if raw is None:
        raise SpreadsheetError("нужен адрес ячейки (cell)")
    row, col = parse_cell_address(raw)
    if row > SHEET_EDIT_MAX_ROWS or col > SHEET_EDIT_MAX_COLS:
        raise SpreadsheetError(
            f"адрес вне лимита правки: строка до {SHEET_EDIT_MAX_ROWS}, "
            f"столбец до {SHEET_EDIT_MAX_COLS}"
        )
    return row, col


def _validate_formula(formula: Any) -> str:
    if not isinstance(formula, str):
        raise SpreadsheetError("формула должна быть строкой")
    cleaned = formula.strip()
    if not cleaned.startswith("=") or len(cleaned) < 2:
        raise SpreadsheetError("формула должна начинаться с = (например =SUM(B2:D2))")
    if len(cleaned) > SHEET_EDIT_MAX_FORMULA_CHARS:
        raise SpreadsheetError(f"формула не длиннее {SHEET_EDIT_MAX_FORMULA_CHARS} символов")
    if "\n" in cleaned or "\r" in cleaned:
        raise SpreadsheetError("формула не должна содержать переводы строк")
    if _CONTROL_CHARS_RE.search(cleaned):
        raise SpreadsheetError("формула содержит недопустимые управляющие символы")
    if (
        _EXTERNAL_LINK_RE.search(cleaned)
        or "http://" in cleaned.lower()
        or "https://" in cleaned.lower()
    ):
        raise SpreadsheetError("внешние ссылки в формулах не поддерживаются")
    if _DANGEROUS_FORMULA_RE.search(cleaned):
        raise SpreadsheetError("сетевые/DDE-функции в формулах не поддерживаются")
    return cleaned


def _validate_cell_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise SpreadsheetError("значение должно быть конечным числом")
        return value
    if isinstance(value, str):
        if len(value) > SHEET_EDIT_MAX_VALUE_CHARS:
            raise SpreadsheetError(f"значение ячейки длиннее {SHEET_EDIT_MAX_VALUE_CHARS} символов")
        if _CONTROL_CHARS_RE.search(value):
            raise SpreadsheetError("значение ячейки содержит недопустимые управляющие символы")
        if value.startswith("="):
            raise SpreadsheetError("для формулы используйте операцию set_formula")
        return value
    raise SpreadsheetError("значение ячейки должно быть числом, строкой, булевым или null")


def _style_targets(op: dict[str, Any]) -> list[tuple[int, int]]:
    raw_cell = op.get("cell", op.get("address"))
    raw_range = op.get("range")
    if raw_cell is not None and raw_range is not None:
        raise SpreadsheetError("укажите либо cell, либо range — не оба сразу")
    if raw_cell is None and raw_range is None:
        raise SpreadsheetError("нужен cell или range")
    if raw_cell is not None:
        row, col = _op_cell({"cell": raw_cell})
        return [(row, col)]
    r1, c1, r2, c2 = parse_range_address(raw_range)
    if r2 > SHEET_EDIT_MAX_ROWS or c2 > SHEET_EDIT_MAX_COLS:
        raise SpreadsheetError(
            f"диапазон вне лимита правки: строки до {SHEET_EDIT_MAX_ROWS}, "
            f"столбцы до {SHEET_EDIT_MAX_COLS}"
        )
    total = (r2 - r1 + 1) * (c2 - c1 + 1)
    if total > SHEET_EDIT_MAX_STYLE_CELLS:
        raise SpreadsheetError(f"диапазон стилей больше {SHEET_EDIT_MAX_STYLE_CELLS} ячеек")
    return [(row, col) for row in range(r1, r2 + 1) for col in range(c1, c2 + 1)]


def _apply_style(workbook: Any, op: dict[str, Any], *, new_workbook: bool = False) -> None:
    from openpyxl.styles import Alignment, Color, Font, PatternFill

    ws = _resolve_sheet(workbook, op, new_workbook=new_workbook)
    targets = _style_targets(op)

    allowed = {"bold", "italic", "fill", "font_color", "number_format", "align"}
    provided = [key for key in allowed if key in op and op[key] is not None]
    if not provided:
        raise SpreadsheetError(
            "set_style требует хотя бы один стиль: bold, italic, fill, "
            "font_color, number_format или align"
        )
    bold = op.get("bold")
    italic = op.get("italic")
    if bold is not None and not isinstance(bold, bool):
        raise SpreadsheetError("bold должен быть boolean")
    if italic is not None and not isinstance(italic, bool):
        raise SpreadsheetError("italic должен быть boolean")
    fill = _normalize_hex_color(op["fill"], "fill") if op.get("fill") is not None else None
    font_color = (
        _normalize_hex_color(op["font_color"], "font_color")
        if op.get("font_color") is not None
        else None
    )
    number_format = op.get("number_format")
    if number_format is not None:
        if not isinstance(number_format, str) or not number_format.strip():
            raise SpreadsheetError("number_format должен быть непустой строкой")
        number_format = number_format.strip()
        if len(number_format) > 100:
            raise SpreadsheetError("number_format не длиннее 100 символов")
    align = op.get("align")
    if align is not None and align not in _ALIGNS:
        raise SpreadsheetError("align должен быть одним из: left, center, right, justify")

    for row, col in targets:
        cell = ws.cell(row=row, column=col)
        if bold is not None or italic is not None or font_color is not None:
            font = copy.copy(cell.font) if cell.font is not None else Font()
            if bold is not None:
                font = copy.copy(font)
                font.bold = bold
            if italic is not None:
                font = copy.copy(font)
                font.italic = italic
            if font_color is not None:
                font = copy.copy(font)
                font.color = Color(rgb=f"FF{font_color}")
            cell.font = font
        if fill is not None:
            cell.fill = PatternFill(
                fill_type="solid", start_color=f"FF{fill}", end_color=f"FF{fill}"
            )
        if number_format is not None:
            cell.number_format = number_format
        if align is not None:
            current = cell.alignment
            cell.alignment = Alignment(
                horizontal=align,
                vertical=getattr(current, "vertical", None),
                wrap_text=getattr(current, "wrap_text", None),
            )


def apply_ops_bytes(
    input_data: bytes | None,
    source_filename: str | None,
    ops: Any,
) -> tuple[bytes, dict[str, Any]]:
    """Apply validated operations to an XLSX workbook and return new bytes.

    ``input_data=None`` creates a fresh workbook with the default sheet
    ``Лист1``. The source bytes are never modified in place.
    """
    from openpyxl import Workbook, load_workbook

    if not isinstance(ops, list) or not ops:
        raise SpreadsheetError("ops должен быть непустым массивом операций")
    if len(ops) > SHEET_EDIT_MAX_OPS:
        raise SpreadsheetError(f"не более {SHEET_EDIT_MAX_OPS} операций за вызов")

    if input_data is not None:
        source_name = source_filename or SHEET_DEFAULT_FILENAME
        ext = sheet_extension(source_name)
        if ext in SHEET_MACRO_EXTENSIONS:
            if ext in {".xlsm", ".xlsb"}:
                raise SpreadsheetError("макросы не поддерживаем")
            raise SpreadsheetError("формат .xls не поддерживается — сохраните файл как .xlsx")
        if ext not in SHEET_EDIT_EXTENSIONS:
            raise SpreadsheetError("правка поддерживается только для .xlsx")
        _require_file_size(len(input_data), source_name)
        _check_xlsx_zip(input_data, label="книга Excel")
        try:
            workbook = load_workbook(
                BytesIO(input_data),
                read_only=False,
                data_only=False,
                keep_vba=False,
                keep_links=False,
            )
        except SpreadsheetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise SpreadsheetError("не удалось открыть книгу Excel") from exc
    else:
        workbook = Workbook()
        active = workbook.active
        active.title = SHEET_DEFAULT_SHEET_TITLE

    created_new = input_data is None
    try:
        for index, op in enumerate(ops, start=1):
            if not isinstance(op, dict):
                raise SpreadsheetError(f"операция {index}: ожидается объект")
            op = _normalize_op_keys(op)
            name = op.get("op", op.get("type"))
            if name is None:
                raise SpreadsheetError(f"операция {index}: не указан тип (op)")
            if not isinstance(name, str):
                raise SpreadsheetError(f"операция {index}: op должен быть строкой")

            if name == "set_cell":
                ws = _resolve_sheet(workbook, op, new_workbook=created_new)
                row, col = _op_cell(op)
                if "value" not in op:
                    raise SpreadsheetError(f"операция {index}: set_cell требует value")
                value = _validate_cell_value(op.get("value"))
                ws.cell(row=row, column=col, value=value)

            elif name == "set_formula":
                ws = _resolve_sheet(workbook, op, new_workbook=created_new)
                row, col = _op_cell(op)
                formula = _validate_formula(op.get("formula"))
                ws.cell(row=row, column=col, value=formula)

            elif name == "merge_cells":
                ws = _resolve_sheet(workbook, op, new_workbook=created_new)
                raw_range = op.get("range")
                r1, c1, r2, c2 = parse_range_address(raw_range)
                if r1 == r2 and c1 == c2:
                    raise SpreadsheetError(
                        f"операция {index}: merge_cells требует диапазон из 2+ ячеек"
                    )
                if r2 > SHEET_EDIT_MAX_ROWS or c2 > SHEET_EDIT_MAX_COLS:
                    raise SpreadsheetError(f"операция {index}: диапазон вне лимита правки")
                cell_count = (r2 - r1 + 1) * (c2 - c1 + 1)
                if cell_count > SHEET_EDIT_MAX_MERGE_CELLS:
                    raise SpreadsheetError(
                        f"операция {index}: объединение больше {SHEET_EDIT_MAX_MERGE_CELLS} ячеек"
                    )
                for existing in ws.merged_cells.ranges:
                    if (
                        r1 <= existing.max_row
                        and r2 >= existing.min_row
                        and c1 <= existing.max_col
                        and c2 >= existing.min_col
                    ):
                        raise SpreadsheetError(
                            f"операция {index}: объединение пересекается с существующим"
                        )
                try:
                    ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
                except ValueError as exc:
                    raise SpreadsheetError(
                        f"операция {index}: объединение пересекается с существующим"
                    ) from exc

            elif name == "set_style":
                _apply_style(workbook, op, new_workbook=created_new)

            elif name == "add_sheet":
                sheet_name = validate_sheet_name(op.get("name"))
                if sheet_name in workbook.sheetnames:
                    raise SpreadsheetError(f"операция {index}: лист «{sheet_name}» уже существует")
                if len(workbook.sheetnames) >= SHEET_EDIT_MAX_SHEETS:
                    raise SpreadsheetError(
                        f"операция {index}: не более {SHEET_EDIT_MAX_SHEETS} листов"
                    )
                if created_new and _is_default_empty_sheet(workbook):
                    # A new workbook should not keep an empty «Лист1» next to
                    # the requested sheet; adopt the requested name instead.
                    workbook.worksheets[0].title = sheet_name
                else:
                    workbook.create_sheet(title=sheet_name)

            elif name == "rename_sheet":
                old_raw = _coerce_sheet_text(op.get("sheet"))
                if isinstance(old_raw, str) and old_raw.strip():
                    old_name = old_raw.strip()
                    if old_name in workbook.sheetnames:
                        target_sheet = workbook[old_name]
                    elif len(workbook.sheetnames) == 1:
                        # Single-sheet book: accept a guessed default alias such as
                        # "Sheet" (openpyxl) for the only real sheet.
                        target_sheet = workbook.worksheets[0]
                        old_name = target_sheet.title
                    else:
                        raise SpreadsheetError(f"операция {index}: лист не найден: {old_name}")
                elif len(workbook.sheetnames) == 1:
                    # Omitted sheet on a single-sheet book is unambiguous.
                    target_sheet = workbook.worksheets[0]
                    old_name = target_sheet.title
                else:
                    raise SpreadsheetError(f"операция {index}: rename_sheet требует sheet")
                new_name_raw = _coerce_sheet_text(op.get("name"))
                if not isinstance(new_name_raw, str) or not new_name_raw.strip():
                    raise SpreadsheetError(
                        f"операция {index}: rename_sheet требует name (имя листа); "
                        "проверь ключи аргументов (op, sheet, name)"
                    )
                new_name = validate_sheet_name(new_name_raw)
                if new_name != old_name and new_name in workbook.sheetnames:
                    raise SpreadsheetError(f"операция {index}: лист «{new_name}» уже существует")
                target_sheet.title = new_name

            elif name == "set_column_width":
                ws = _resolve_sheet(workbook, op, new_workbook=created_new)
                column = op.get("column", op.get("col"))
                if not isinstance(column, str):
                    raise SpreadsheetError(
                        f"операция {index}: set_column_width требует column (например B)"
                    )
                column = column.strip().upper()
                if not _COLUMN_RE.match(column):
                    raise SpreadsheetError(
                        f"операция {index}: недопустимая буква столбца: {column!r}"
                    )
                col_index = column_index(column)
                if col_index > SHEET_EDIT_MAX_COLS:
                    raise SpreadsheetError(
                        f"операция {index}: столбец вне лимита правки (до {SHEET_EDIT_MAX_COLS})"
                    )
                width = op.get("width")
                if isinstance(width, bool) or not isinstance(width, (int, float)):
                    raise SpreadsheetError(f"операция {index}: width должен быть числом")
                width = float(width)
                if not math.isfinite(width) or width < 1 or width > SHEET_EDIT_MAX_WIDTH:
                    raise SpreadsheetError(
                        f"операция {index}: width должен быть от 1 до {int(SHEET_EDIT_MAX_WIDTH)}"
                    )
                ws.column_dimensions[column].width = width

            else:
                raise SpreadsheetError(f"операция {index}: неизвестная операция «{name}»")

        if len(workbook.sheetnames) > SHEET_EDIT_MAX_SHEETS:
            raise SpreadsheetError(f"не более {SHEET_EDIT_MAX_SHEETS} листов")

        # Drop an untouched default-named sheet (Лист1/Sheet/Sheet1) when a
        # workbook already has other non-empty sheets, and make sure the active
        # sheet is not an empty leftover. Models often add a second edit on top
        # of an intermediate file and bring the default sheet back.
        def _sheet_is_empty(sheet: Any) -> bool:
            return (
                int(sheet.max_row or 0) <= 1
                and int(sheet.max_column or 0) <= 1
                and sheet["A1"].value is None
            )

        if len(workbook.sheetnames) > 1:
            default_names = {SHEET_DEFAULT_SHEET_TITLE, "Sheet", "Sheet1"}
            for sheet in list(workbook.worksheets):
                if (
                    sheet.title in default_names
                    and _sheet_is_empty(sheet)
                    and any(
                        other is not sheet and not _sheet_is_empty(other)
                        for other in workbook.worksheets
                    )
                ):
                    workbook.remove(sheet)
        if workbook.worksheets:
            active_sheet = workbook.active
            if active_sheet is None or _sheet_is_empty(active_sheet):
                for sheet in workbook.worksheets:
                    if not _sheet_is_empty(sheet):
                        workbook.active = workbook.worksheets.index(sheet)
                        break

        buffer = BytesIO()
        workbook.save(buffer)
        output = buffer.getvalue()
        if len(output) > SHEET_MAX_OUTPUT_BYTES:
            raise SpreadsheetTooLargeError(
                "результат таблицы превышает лимит размера "
                f"({SHEET_MAX_OUTPUT_BYTES // (1024 * 1024)} МБ)"
            )
        _check_xlsx_zip(output, label="результат")
        summary = {
            "sheets": [
                {
                    "name": ws.title,
                    "rows": int(ws.max_row or 0),
                    "cols": int(ws.max_column or 0),
                }
                for ws in workbook.worksheets
            ],
            "operations": len(ops),
            "size_bytes": len(output),
        }
        return output, summary
    finally:
        workbook.close()


# --- subprocess entry point -----------------------------------------------------


def _cli_read(request: dict[str, Any]) -> dict[str, Any]:
    input_path = Path(str(request["input_path"]))
    filename = str(request.get("filename") or input_path.name)
    if not input_path.is_file():
        raise SpreadsheetError("файл не найден")
    data = input_path.read_bytes()
    _require_file_size(len(data), filename)
    parsed = parse_sheet_bytes(
        data,
        filename,
        sheet=request.get("sheet"),
        cell_range=request.get("range"),
        max_sheets=int(request.get("max_sheets", SHEET_MAX_SHEETS)),
        max_rows=int(request.get("max_rows", SHEET_MAX_ROWS)),
        max_cols=int(request.get("max_cols", SHEET_MAX_COLS)),
        max_cells=int(request.get("max_cells", SHEET_MAX_CELLS)),
    )
    parsed["sha256"] = hashlib.sha256(data).hexdigest()
    return parsed


def _cli_edit(request: dict[str, Any]) -> dict[str, Any]:
    input_path_raw = request.get("input_path")
    input_data: bytes | None = None
    source_filename = request.get("source_filename")
    if input_path_raw:
        input_path = Path(str(input_path_raw))
        if not input_path.is_file():
            raise SpreadsheetError("исходный файл не найден")
        input_data = input_path.read_bytes()
    output_path = Path(str(request["output_path"]))
    output, summary = apply_ops_bytes(input_data, source_filename, request.get("ops"))
    output_path.write_bytes(output)
    return summary


def main() -> None:
    """Subprocess entry: argv = request_json_path result_json_path."""
    request_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        mode = request.get("mode")
        if mode == "read":
            data = _cli_read(request)
        elif mode == "edit":
            data = _cli_edit(request)
        else:
            raise SpreadsheetError("неизвестный режим обработки таблицы")
        result: dict[str, Any] = {"status": "ok", "data": data}
    except SpreadsheetTooLargeError as exc:
        result = {"status": "error", "kind": "too_large", "error": str(exc)}
    except SpreadsheetError as exc:
        result = {"status": "error", "kind": "invalid", "error": str(exc)}
    except Exception:  # noqa: BLE001 - never crash the worker without a result
        result = {
            "status": "error",
            "kind": "failed",
            "error": "не удалось обработать таблицу",
        }
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    main()
