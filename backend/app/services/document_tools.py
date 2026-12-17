"""Safe document reading and editing for DOCX/PDF skills (doc_read/doc_edit).

Pure functions with no database/network access. Used directly by unit tests and
as a subprocess entry point (``python app/services/document_tools.py <req> <res>``)
so untrusted documents are parsed/edited in a separate interpreter with timeout
and resource limits.

Security rules:
- macros/VBA are never executed or written (macro extensions and
  ``vbaProject.bin`` are rejected; python-docx cannot save macros);
- PDF text is never rewritten (only page structure operations);
- encrypted PDFs are rejected instead of attempting password cracking;
- external links are not fetched;
- only caller-provided temporary files are used.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

# --- limits (mirrored in docs/06-contracts/step-2.2.1-doc-generate-design.md) ---

DOC_MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB input
DOC_MAX_OUTPUT_BYTES = 25 * 1024 * 1024  # 25 MB edited document
DOC_MAX_PARAGRAPHS = 5_000
DOC_MAX_TABLES = 100
DOC_MAX_TABLE_CELLS = 300
DOC_MAX_PARAGRAPH_CHARS = 2_000
DOC_MAX_CELL_CHARS = 2_000
DOC_MAX_PDF_PAGES = 500
DOC_MAX_PDF_PAGE_CHARS = 8_000
DOC_READ_DEFAULT_LIMIT = 150
DOC_READ_MAX_LIMIT = 300

DOC_EDIT_MAX_OPS = 50
DOC_MAX_PARAGRAPH_TEXT = 32_767
DOC_MAX_FIND_REPLACE = 10_000
DOC_ZIP_MAX_ENTRIES = 2_000
DOC_ZIP_MAX_UNCOMPRESSED = 200 * 1024 * 1024
DOC_ZIP_MAX_RATIO = 100.0

DOC_READ_EXTENSIONS = frozenset({".docx", ".pdf"})
DOC_EDIT_EXTENSIONS = frozenset({".docx", ".pdf"})
MACRO_EXTENSIONS = frozenset({".docm", ".dotm"})
LEGACY_DOC_EXTENSIONS = frozenset({".doc", ".odt", ".rtf"})
XLSX_EXTENSIONS = frozenset({".xlsx", ".xlsm", ".xlsb", ".xls", ".csv"})

DOCX_STYLES = {
    "normal": "Normal",
    "heading1": "Heading 1",
    "heading2": "Heading 2",
    "heading3": "Heading 3",
    "list_bullet": "List Bullet",
    "list_number": "List Number",
}
DOCX_OPERATIONS = frozenset(
    {
        "replace_text",
        "set_paragraph",
        "insert_paragraph",
        "append_paragraph",
        "delete_paragraph",
        "set_table_cell",
    }
)
PDF_OPERATIONS = frozenset({"delete_pages", "rotate_pages", "reorder_pages", "merge_pdf"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class DocumentToolError(ValueError):
    """User-facing validation/format error (safe to show to the model/user)."""


class DocumentTooLargeError(DocumentToolError):
    """The input or resulting document exceeds the configured size limit."""


def document_extension(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def _require_file_size(data: bytes, name: str) -> None:
    if len(data) > DOC_MAX_FILE_BYTES:
        raise DocumentTooLargeError(
            f"файл «{name}» слишком большой для работы с документом "
            f"(лимит {DOC_MAX_FILE_BYTES // (1024 * 1024)} МБ)"
        )


def _check_text_chars(value: Any, field: str, *, max_chars: int, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        raise DocumentToolError(f"{field} должен быть строкой")
    if not allow_empty and not value:
        raise DocumentToolError(f"{field} не может быть пустым")
    if _CONTROL_CHARS_RE.search(value):
        raise DocumentToolError(f"{field} содержит недопустимые управляющие символы")
    if len(value) > max_chars:
        raise DocumentToolError(f"{field} длиннее {max_chars} символов")
    return value


def validate_document_extension(filename: str, *, for_edit: bool = False) -> str:
    """Validate extension and return it; gives actionable hints for other types."""
    ext = document_extension(filename)
    if ext in XLSX_EXTENSIONS:
        raise DocumentToolError(
            "для таблиц .xlsx используйте скиллы spreadsheet_read / spreadsheet_edit"
        )
    if ext in MACRO_EXTENSIONS:
        raise DocumentToolError("макросы не поддерживаем")
    if ext in LEGACY_DOC_EXTENSIONS:
        raise DocumentToolError(f"формат {ext} не поддерживается — сохраните документ как .docx")
    if ext not in (DOC_EDIT_EXTENSIONS if for_edit else DOC_READ_EXTENSIONS):
        raise DocumentToolError("поддерживаются только документы .docx и .pdf")
    return ext


def _check_docx_zip(data: bytes, *, label: str = "документ") -> None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > DOC_ZIP_MAX_ENTRIES:
                raise DocumentToolError(f"{label} содержит слишком много частей")
            total_uncompressed = sum(info.file_size for info in infos)
            total_compressed = sum(info.compress_size for info in infos)
            if total_uncompressed > DOC_ZIP_MAX_UNCOMPRESSED:
                raise DocumentToolError(f"{label} распаковывается сверх лимита размера")
            if total_compressed > 0 and total_uncompressed / total_compressed > DOC_ZIP_MAX_RATIO:
                raise DocumentToolError(f"{label} выглядит как zip-бомба")
            for info in infos:
                if Path(info.filename).name.lower() == "vbaproject.bin":
                    raise DocumentToolError("макросы не поддерживаем")
    except zipfile.BadZipFile as exc:
        raise DocumentToolError(f"{label} повреждён или не является DOCX") from exc


def _open_pdf(data: bytes) -> Any:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - malformed/encrypted PDF
        raise DocumentToolError("не удалось разобрать PDF") from exc
    if reader.is_encrypted:
        raise DocumentToolError("PDF защищён паролем — снимите защиту паролем и повторите")
    return reader


# --- DOCX reading ---------------------------------------------------------------


def _truncate_text(text: str, limit: int) -> tuple[str, bool]:
    if len(text) > limit:
        return text[:limit], True
    return text, False


def _read_docx(
    data: bytes,
    *,
    start: int = 0,
    limit: int = DOC_READ_DEFAULT_LIMIT,
) -> dict[str, Any]:
    from docx import Document

    if start < 0:
        raise DocumentToolError("start должен быть >= 0")
    if limit < 1 or limit > DOC_READ_MAX_LIMIT:
        raise DocumentToolError(f"limit должен быть от 1 до {DOC_READ_MAX_LIMIT}")
    _check_docx_zip(data, label="документ DOCX")
    try:
        document = Document(BytesIO(data))
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - malformed docx
        raise DocumentToolError("не удалось разобрать документ DOCX") from exc

    all_paragraphs = document.paragraphs
    paragraph_count = len(all_paragraphs)
    max_paragraphs = min(paragraph_count, DOC_MAX_PARAGRAPHS)
    selected = (
        all_paragraphs[start : min(start + limit, max_paragraphs)] if start < max_paragraphs else []
    )
    truncated = paragraph_count > DOC_MAX_PARAGRAPHS or start + limit < paragraph_count
    paragraphs: list[dict[str, Any]] = []
    for offset, paragraph in enumerate(selected):
        text, cut = _truncate_text(paragraph.text or "", DOC_MAX_PARAGRAPH_CHARS)
        if cut:
            truncated = True
        style = getattr(getattr(paragraph, "style", None), "name", None)
        paragraphs.append({"index": start + offset, "style": style, "text": text})

    tables: list[dict[str, Any]] = []
    total_cells = 0
    for table_index, table in enumerate(document.tables):
        if table_index >= DOC_MAX_TABLES:
            truncated = True
            break
        rows = len(table.rows)
        cols = len(table.columns)
        cells: list[dict[str, Any]] = []
        stop_cells = False
        for row_index, row in enumerate(table.rows):
            for col_index, cell in enumerate(row.cells):
                if total_cells >= DOC_MAX_TABLE_CELLS:
                    truncated = True
                    stop_cells = True
                    break
                cell_text = "\n".join(p.text for p in cell.paragraphs)
                cell_text, cut = _truncate_text(cell_text, DOC_MAX_CELL_CHARS)
                if cut:
                    truncated = True
                cells.append({"row": row_index, "col": col_index, "text": cell_text})
                total_cells += 1
            if stop_cells:
                break
        tables.append({"index": table_index, "rows": rows, "cols": cols, "cells": cells})
        if stop_cells:
            break

    return {
        "format": "docx",
        "sha256": hashlib.sha256(data).hexdigest(),
        "paragraph_count": paragraph_count,
        "paragraphs": paragraphs,
        "tables": tables,
        "truncated": truncated,
    }


# --- PDF reading ----------------------------------------------------------------


def _read_pdf(data: bytes, *, page: int | None = None) -> dict[str, Any]:
    reader = _open_pdf(data)
    page_count = len(reader.pages)
    if page is not None:
        if page < 1 or page > page_count:
            raise DocumentToolError(
                f"страница {page} вне диапазона (в документе {page_count} стр.)"
            )
        if page > DOC_MAX_PDF_PAGES:
            raise DocumentToolError(f"поддерживается не более {DOC_MAX_PDF_PAGES} страниц")
        try:
            text = reader.pages[page - 1].extract_text() or ""
        except Exception as exc:  # noqa: BLE001 - broken page streams
            raise DocumentToolError("не удалось извлечь текст страницы PDF") from exc
        text, truncated = _truncate_text(text, DOC_MAX_PDF_PAGE_CHARS)
        return {
            "format": "pdf",
            "sha256": hashlib.sha256(data).hexdigest(),
            "page_count": page_count,
            "page": page,
            "text": text,
            "truncated": truncated,
        }

    limit = min(page_count, DOC_MAX_PDF_PAGES)
    pages: list[dict[str, int]] = []
    for number in range(1, limit + 1):
        try:
            text = reader.pages[number - 1].extract_text() or ""
        except Exception:  # noqa: BLE001 - a broken page still counts, chars=0
            text = ""
        pages.append({"page": number, "chars": len(text)})
    return {
        "format": "pdf",
        "sha256": hashlib.sha256(data).hexdigest(),
        "page_count": page_count,
        "pages": pages,
        "truncated": page_count > DOC_MAX_PDF_PAGES,
    }


def read_document_bytes(
    data: bytes,
    filename: str,
    *,
    start: int = 0,
    limit: int = DOC_READ_DEFAULT_LIMIT,
    page: int | None = None,
) -> dict[str, Any]:
    ext = validate_document_extension(filename)
    _require_file_size(data, filename)
    if ext == ".docx":
        return _read_docx(data, start=start, limit=limit)
    return _read_pdf(data, page=page)


# --- DOCX editing ---------------------------------------------------------------


def _set_paragraph_text(paragraph: Any, text: str) -> None:
    runs = paragraph.runs
    if runs:
        runs[0].text = text
        for run in runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(text)


def _find_offsets(text: str, needle: str) -> list[tuple[int, int]]:
    offsets: list[tuple[int, int]] = []
    position = 0
    while True:
        found = text.find(needle, position)
        if found == -1:
            break
        offsets.append((found, found + len(needle)))
        position = found + len(needle)
    return offsets


def _locate_start_run(boundaries: list[tuple[int, int]], offset: int) -> int:
    """Index of the run containing the first character at ``offset``."""
    for index, (start, end) in enumerate(boundaries):
        if start <= offset < end:
            return index
    return len(boundaries) - 1


def _locate_end_run(boundaries: list[tuple[int, int]], offset: int) -> int:
    """Index of the run containing the last character before ``offset``."""
    for index, (start, end) in enumerate(boundaries):
        if start < offset <= end:
            return index
    return len(boundaries) - 1


def _replace_in_paragraph(paragraph: Any, find: str, replace: str, replace_all: bool) -> int:
    runs = paragraph.runs
    if not runs:
        full = paragraph.text or ""
        if find not in full:
            return 0
        count = full.count(find) if replace_all else 1
        new_text = full.replace(find, replace) if replace_all else full.replace(find, replace, 1)
        paragraph.add_run(new_text)
        return count

    texts = [run.text or "" for run in runs]
    full = "".join(texts)
    if find not in full:
        return 0
    occurrences = _find_offsets(full, find)
    if not replace_all:
        occurrences = occurrences[:1]

    boundaries: list[tuple[int, int]] = []
    position = 0
    for text in texts:
        boundaries.append((position, position + len(text)))
        position += len(text)

    # Per-run edits (local_start, local_end, inserted_text). Unaffected text
    # stays in its original run, so run-level formatting outside the match is
    # preserved; the replacement takes the formatting of the first matched run.
    edits: list[list[tuple[int, int, str]]] = [[] for _ in runs]
    for start, end in occurrences:
        start_run = _locate_start_run(boundaries, start)
        end_run = _locate_end_run(boundaries, end)
        s_start, s_end = boundaries[start_run]
        if start_run == end_run:
            edits[start_run].append((start - s_start, end - s_start, replace))
            continue
        edits[start_run].append((start - s_start, s_end - s_start, replace))
        for middle in range(start_run + 1, end_run):
            m_start, m_end = boundaries[middle]
            if m_end > m_start:
                edits[middle].append((0, m_end - m_start, ""))
        e_start, _e_end = boundaries[end_run]
        edits[end_run].append((0, end - e_start, ""))

    for index, run in enumerate(runs):
        operations = edits[index]
        if not operations:
            continue
        text = texts[index]
        for local_start, local_end, inserted in sorted(
            operations, key=lambda item: item[0], reverse=True
        ):
            text = text[:local_start] + inserted + text[local_end:]
        run.text = text
    return len(occurrences)


def _iter_cell_paragraphs(table: Any) -> list[Any]:
    paragraphs: list[Any] = []
    seen: set[int] = set()
    for row in table.rows:
        for cell in row.cells:
            key = id(cell._tc)
            if key in seen:
                continue
            seen.add(key)
            paragraphs.extend(cell.paragraphs)
    return paragraphs


def _header_footer_parts(document: Any) -> list[Any]:
    parts: list[Any] = []
    seen: set[int] = set()
    for section in document.sections:
        attrs = ["header", "footer"]
        if getattr(section, "different_first_page_header_footer", False):
            attrs.extend(["first_page_header", "first_page_footer"])
        if getattr(document.settings, "odd_and_even_pages_header_footer", False):
            attrs.extend(["even_page_header", "even_page_footer"])
        for attr in attrs:
            try:
                part = getattr(section, attr, None)
            except Exception:  # noqa: BLE001 - undefined header/footer part
                part = None
            if part is None or not hasattr(part, "_element"):
                continue
            key = id(part._element)
            if key in seen:
                continue
            seen.add(key)
            parts.append(part)
    return parts


def _replace_text_in_document(document: Any, find: str, replace: str, replace_all: bool) -> int:
    paragraphs: list[Any] = list(document.paragraphs)
    for table in document.tables:
        paragraphs.extend(_iter_cell_paragraphs(table))
    for part in _header_footer_parts(document):
        paragraphs.extend(part.paragraphs)
        for table in getattr(part, "tables", []):
            paragraphs.extend(_iter_cell_paragraphs(table))

    total = 0
    for paragraph in paragraphs:
        count = _replace_in_paragraph(paragraph, find, replace, replace_all)
        total += count
        if count and not replace_all:
            break
    return total


def _resolve_style(document: Any, style_code: Any) -> str | None:
    if style_code is None:
        return None
    if not isinstance(style_code, str):
        raise DocumentToolError("style должен быть строкой")
    code = style_code.strip().lower()
    if code not in DOCX_STYLES:
        raise DocumentToolError(
            "неизвестный стиль; допустимы: normal, heading1, heading2, heading3, "
            "list_bullet, list_number"
        )
    style_name = DOCX_STYLES[code]
    try:
        document.styles[style_name]
    except KeyError as exc:
        raise DocumentToolError(f"в документе нет стиля «{style_name}»") from exc
    return style_name


def _require_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DocumentToolError(f"{field} должен быть целым числом")
    return value


def _docx_new_paragraph(document: Any, text: str, style: str | None) -> Any:
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph

    new_p = OxmlElement("w:p")
    new_para = Paragraph(new_p, document._body)
    if style:
        new_para.style = style
    new_para.add_run(text)
    return new_para


def _apply_docx_op(document: Any, op: dict[str, Any], results: list[dict[str, Any]]) -> int:
    name = op.get("op", op.get("type"))
    if name == "replace_text":
        find = _check_text_chars(
            op.get("find"), "find", max_chars=DOC_MAX_FIND_REPLACE, allow_empty=False
        )
        replace = _check_text_chars(
            op.get("replace", ""), "replace", max_chars=DOC_MAX_FIND_REPLACE
        )
        replace_all = op.get("all", True)
        if not isinstance(replace_all, bool):
            raise DocumentToolError("all должен быть boolean")
        expected = op.get("expected_count")
        if expected is not None:
            expected = _require_int(expected, "expected_count")
            if expected < 0:
                raise DocumentToolError("expected_count должен быть >= 0")
        count = _replace_text_in_document(document, find, replace, replace_all)
        if expected is not None and count != expected:
            raise DocumentToolError(
                f"ожидалось замен: {expected}, выполнено: {count} — документ не сохранён"
            )
        results.append({"op": "replace_text", "replaced": count})
        return count

    if name == "set_paragraph":
        index = _require_int(op.get("index"), "index")
        paragraphs = document.paragraphs
        if index < 0 or index >= len(paragraphs):
            raise DocumentToolError(f"абзац {index} вне диапазона (в документе {len(paragraphs)})")
        text = _check_text_chars(op.get("text"), "text", max_chars=DOC_MAX_PARAGRAPH_TEXT)
        _set_paragraph_text(paragraphs[index], text)
        results.append({"op": "set_paragraph", "index": index})
        return 0

    if name == "insert_paragraph":
        after_raw = op.get("after_index")
        before_raw = op.get("before_index")
        if (after_raw is None) == (before_raw is None):
            raise DocumentToolError("нужен ровно один из after_index или before_index")
        paragraphs = document.paragraphs
        if after_raw is not None:
            index = _require_int(after_raw, "after_index")
        else:
            index = _require_int(before_raw, "before_index")
        if index < 0 or index >= len(paragraphs):
            raise DocumentToolError(f"абзац {index} вне диапазона (в документе {len(paragraphs)})")
        text = _check_text_chars(op.get("text"), "text", max_chars=DOC_MAX_PARAGRAPH_TEXT)
        style = _resolve_style(document, op.get("style"))
        ref = paragraphs[index]
        new_para = _docx_new_paragraph(document, text, style)
        if after_raw is not None:
            ref._p.addnext(new_para._p)
        else:
            ref._p.addprevious(new_para._p)
        results.append({"op": "insert_paragraph"})
        return 0

    if name == "append_paragraph":
        text = _check_text_chars(op.get("text"), "text", max_chars=DOC_MAX_PARAGRAPH_TEXT)
        style = _resolve_style(document, op.get("style"))
        paragraph = document.add_paragraph()
        if style:
            paragraph.style = style
        paragraph.add_run(text)
        results.append({"op": "append_paragraph"})
        return 0

    if name == "delete_paragraph":
        index = _require_int(op.get("index"), "index")
        paragraphs = document.paragraphs
        if index < 0 or index >= len(paragraphs):
            raise DocumentToolError(f"абзац {index} вне диапазона (в документе {len(paragraphs)})")
        element = paragraphs[index]._element
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)
        results.append({"op": "delete_paragraph", "index": index})
        return 0

    if name == "set_table_cell":
        table_index = _require_int(op.get("table"), "table")
        row_index = _require_int(op.get("row"), "row")
        col_index = _require_int(op.get("col"), "col")
        tables = document.tables
        if table_index < 0 or table_index >= len(tables):
            raise DocumentToolError(
                f"таблица {table_index} вне диапазона (в документе {len(tables)})"
            )
        table = tables[table_index]
        if row_index < 0 or row_index >= len(table.rows):
            raise DocumentToolError(
                f"строка {row_index} вне диапазона таблицы (строк: {len(table.rows)})"
            )
        if col_index < 0 or col_index >= len(table.columns):
            raise DocumentToolError(
                f"столбец {col_index} вне диапазона таблицы (колонок: {len(table.columns)})"
            )
        text = _check_text_chars(op.get("text"), "text", max_chars=DOC_MAX_PARAGRAPH_TEXT)
        table.cell(row_index, col_index).text = text
        results.append(
            {"op": "set_table_cell", "table": table_index, "row": row_index, "col": col_index}
        )
        return 0

    if name in PDF_OPERATIONS:
        raise DocumentToolError(f"операция {name} не поддерживается для DOCX")
    raise DocumentToolError(f"неизвестная операция «{name}»")


def _edit_docx(data: bytes, source_name: str, ops: list[Any]) -> tuple[bytes, dict[str, Any]]:
    from docx import Document

    _check_docx_zip(data, label="документ DOCX")
    try:
        document = Document(BytesIO(data))
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("не удалось открыть документ DOCX") from exc

    results: list[dict[str, Any]] = []
    replacements = 0
    for index, op in enumerate(ops, start=1):
        if not isinstance(op, dict):
            raise DocumentToolError(f"операция {index}: ожидается объект")
        name = op.get("op", op.get("type"))
        if name is None:
            raise DocumentToolError(f"операция {index}: не указан тип (op)")
        if not isinstance(name, str):
            raise DocumentToolError(f"операция {index}: op должен быть строкой")
        try:
            replacements += _apply_docx_op(document, op, results)
        except DocumentToolError as exc:
            raise DocumentToolError(f"операция {index}: {exc}") from exc

    buffer = BytesIO()
    try:
        document.save(buffer)
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("не удалось сохранить документ DOCX") from exc
    output = buffer.getvalue()
    if len(output) > DOC_MAX_OUTPUT_BYTES:
        raise DocumentTooLargeError(
            "результат документа превышает лимит размера "
            f"({DOC_MAX_OUTPUT_BYTES // (1024 * 1024)} МБ)"
        )
    _check_docx_zip(output, label="результат")
    summary = {
        "format": "docx",
        "paragraphs": len(document.paragraphs),
        "tables": len(document.tables),
        "operations": len(ops),
        "replacements": replacements,
        "results": results,
    }
    return output, summary


# --- PDF editing ----------------------------------------------------------------


def _validate_page_numbers(
    value: Any, page_count: int, *, field: str, allow_none: bool = False
) -> list[int]:
    if value is None:
        if allow_none:
            return list(range(1, page_count + 1))
        raise DocumentToolError(f"{field} обязателен")
    if not isinstance(value, list) or not value:
        raise DocumentToolError(f"{field} должен быть непустым массивом номеров страниц")
    result: list[int] = []
    for raw in value:
        number = _require_int(raw, field)
        if number < 1 or number > page_count:
            raise DocumentToolError(
                f"{field}: страница {number} вне диапазона (страниц: {page_count})"
            )
        result.append(number)
    if len(set(result)) != len(result):
        raise DocumentToolError(f"{field}: номера страниц не должны повторяться")
    return result


def _edit_pdf(data: bytes, source_name: str, ops: list[Any]) -> tuple[bytes, dict[str, Any]]:
    from pypdf import PdfWriter

    reader = _open_pdf(data)
    pages = list(reader.pages)
    if len(pages) > DOC_MAX_PDF_PAGES:
        raise DocumentToolError(f"поддерживается не более {DOC_MAX_PDF_PAGES} страниц")
    results: list[dict[str, Any]] = []

    def apply_pdf_op(op: dict[str, Any]) -> None:
        nonlocal pages
        name = op.get("op", op.get("type"))
        page_count = len(pages)
        if name == "delete_pages":
            targets = _validate_page_numbers(op.get("pages"), page_count, field="pages")
            if len(targets) >= page_count:
                raise DocumentToolError("нельзя удалить все страницы PDF")
            remove = set(targets)
            pages = [page for idx, page in enumerate(pages, start=1) if idx not in remove]
            results.append({"op": "delete_pages", "pages": targets})
            return
        if name == "rotate_pages":
            targets = _validate_page_numbers(
                op.get("pages"), page_count, field="pages", allow_none=True
            )
            degrees = _require_int(op.get("degrees"), "degrees")
            if degrees not in (90, 180, 270):
                raise DocumentToolError("degrees должен быть 90, 180 или 270")
            for number in targets:
                pages[number - 1].rotate(degrees)
            results.append({"op": "rotate_pages", "pages": targets, "degrees": degrees})
            return
        if name == "reorder_pages":
            order = _validate_page_numbers(op.get("pages"), page_count, field="pages")
            pages = [pages[number - 1] for number in order]
            results.append({"op": "reorder_pages", "pages": order})
            return
        if name == "merge_pdf":
            resolved = op.get("resolved_path")
            if not isinstance(resolved, str) or not resolved:
                raise DocumentToolError("для merge_pdf не указан файл")
            extra_path = Path(resolved)
            if not extra_path.is_file():
                raise DocumentToolError("файл для объединения не найден")
            extra_data = extra_path.read_bytes()
            _require_file_size(extra_data, extra_path.name)
            extra_reader = _open_pdf(extra_data)
            extra_pages = list(extra_reader.pages)
            if len(pages) + len(extra_pages) > DOC_MAX_PDF_PAGES:
                raise DocumentToolError(f"итоговый PDF больше {DOC_MAX_PDF_PAGES} страниц")
            pages.extend(extra_pages)
            results.append({"op": "merge_pdf", "added_pages": len(extra_pages)})
            return
        if name in DOCX_OPERATIONS:
            raise DocumentToolError(
                "правка текста в PDF не поддерживается (вёрстка и встроенные шрифты); "
                "правьте DOCX или пересоздайте документ через doc_generate"
            )
        raise DocumentToolError(f"неизвестная операция «{name}»")

    for index, op in enumerate(ops, start=1):
        if not isinstance(op, dict):
            raise DocumentToolError(f"операция {index}: ожидается объект")
        name = op.get("op", op.get("type"))
        if name is None:
            raise DocumentToolError(f"операция {index}: не указан тип (op)")
        if not isinstance(name, str):
            raise DocumentToolError(f"операция {index}: op должен быть строкой")
        try:
            apply_pdf_op(op)
        except DocumentToolError as exc:
            raise DocumentToolError(f"операция {index}: {exc}") from exc

    if not pages:
        raise DocumentToolError("в результате не осталось страниц PDF")
    writer = PdfWriter()
    for page in pages:
        writer.add_page(page)
    buffer = BytesIO()
    try:
        writer.write(buffer)
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("не удалось сохранить PDF") from exc
    output = buffer.getvalue()
    if len(output) > DOC_MAX_OUTPUT_BYTES:
        raise DocumentTooLargeError(
            f"результат PDF превышает лимит размера ({DOC_MAX_OUTPUT_BYTES // (1024 * 1024)} МБ)"
        )
    summary = {
        "format": "pdf",
        "pages": len(pages),
        "operations": len(ops),
        "results": results,
    }
    return output, summary


def apply_document_ops_bytes(
    input_data: bytes,
    source_filename: str,
    ops: Any,
) -> tuple[bytes, dict[str, Any]]:
    """Apply validated operations to a DOCX/PDF copy and return new bytes.

    The source bytes are never modified in place; any operation failure aborts
    before producing an output.
    """
    ext = validate_document_extension(source_filename, for_edit=True)
    if not isinstance(ops, list) or not ops:
        raise DocumentToolError("ops должен быть непустым массивом операций (1–50)")
    if len(ops) > DOC_EDIT_MAX_OPS:
        raise DocumentToolError(f"не более {DOC_EDIT_MAX_OPS} операций за вызов")
    _require_file_size(input_data, source_filename)
    if ext == ".docx":
        return _edit_docx(input_data, source_filename, ops)
    return _edit_pdf(input_data, source_filename, ops)


# --- subprocess entry point -----------------------------------------------------


def _cli_read(request: dict[str, Any]) -> dict[str, Any]:
    input_path = Path(str(request["input_path"]))
    filename = str(request.get("filename") or input_path.name)
    if not input_path.is_file():
        raise DocumentToolError("файл не найден")
    data = input_path.read_bytes()
    return read_document_bytes(
        data,
        filename,
        start=int(request.get("start", 0)),
        limit=int(request.get("limit", DOC_READ_DEFAULT_LIMIT)),
        page=request.get("page"),
    )


def _cli_edit(request: dict[str, Any]) -> dict[str, Any]:
    input_path = Path(str(request["input_path"]))
    source_filename = str(request.get("source_filename") or input_path.name)
    if not input_path.is_file():
        raise DocumentToolError("исходный файл не найден")
    data = input_path.read_bytes()
    output_path = Path(str(request["output_path"]))
    output, summary = apply_document_ops_bytes(data, source_filename, request.get("ops"))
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
            raise DocumentToolError("неизвестный режим обработки документа")
        result: dict[str, Any] = {"status": "ok", "data": data}
    except DocumentTooLargeError as exc:
        result = {"status": "error", "kind": "too_large", "error": str(exc)}
    except DocumentToolError as exc:
        result = {"status": "error", "kind": "invalid", "error": str(exc)}
    except Exception:  # noqa: BLE001 - never crash the worker without a result
        result = {
            "status": "error",
            "kind": "failed",
            "error": "не удалось обработать документ",
        }
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    main()
