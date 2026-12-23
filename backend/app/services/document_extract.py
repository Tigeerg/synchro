"""Safe text extraction from documents and archives.

Runs as a separate subprocess (``python -m app.services.document_extract``) so a
malformed or hostile file cannot corrupt the API process. No ``eval``/``exec``,
no macros, no network, no external links. Produces a JSON result written to an
output path; the caller owns cleanup of that temp file.
"""

from __future__ import annotations

import json
import re
import stat
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

# Extensions whose content is parsed. ``file`` is the entry point used by the
# subprocess; anything else is reported as unsupported (RAR explicitly).
_SUPPORTED = {
    ".doc",
    ".docx",
    ".pdf",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".odt",
    ".ods",
    ".odp",
    ".epub",
    ".rtf",
    ".html",
    ".htm",
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".conf",
    ".cfg",
    ".log",
    ".zip",
}

# Text-like entries read out of a ZIP archive; everything else is skipped.
_ZIP_TEXT_EXTS = {
    ".txt",
    ".md",
    ".csv",
    ".log",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".conf",
    ".cfg",
}

# Source-code and config formats shipped in a repository (BUG-044): the agent
# must be able to read them like any other text file.
_CODE_EXTENSIONS = {
    ".py",
    ".pyw",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".rs",
    ".go",
    ".java",
    ".kt",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
    ".sh",
    ".bash",
    ".ps1",
    ".bat",
    ".cmd",
    ".sql",
    ".toml",
    ".css",
    ".scss",
    ".vue",
    ".svelte",
    ".r",
}
_SUPPORTED |= _CODE_EXTENSIONS
_ZIP_TEXT_EXTS |= _CODE_EXTENSIONS

# Extension-less dotfiles that are plain text.
_TEXT_BASENAMES = {
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    ".editorconfig",
    ".prettierrc",
    ".eslintrc",
    ".npmrc",
    ".nvmrc",
    "dockerfile",
    "makefile",
}

_PDF_TEXT = ".pdf"
_DOCX_TEXT = ".docx"
_XLSX_TEXT = ".xlsx"
_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".conf",
    ".cfg",
    ".log",
} | _CODE_EXTENSIONS
_PPTX_TEXT = ".pptx"
_DOC_TEXT = ".doc"
_XLS_TEXT = ".xls"
_PPT_TEXT = ".ppt"
_ODF_TEXT = {".odt", ".ods", ".odp"}
_EPUB_TEXT = ".epub"
_RTF_TEXT = ".rtf"
_HTML_TEXT = {".html", ".htm"}
_ZIP = ".zip"

_RESULT_UNSUPPORTED = "unsupported"


def is_text_name(filename: str) -> bool:
    """True for files we read as plain text (code, configs, dotfiles)."""
    base = Path(filename).name.lower()
    if base in _TEXT_BASENAMES:
        return True
    # ``.env``, ``.env.local``, ``.env.example`` — configuration text.
    if base == ".env" or base.startswith(".env."):
        return True
    return Path(base).suffix in _TEXT_EXTENSIONS


def is_extractable(filename: str) -> bool:
    """True when the file name has an extension we can parse in this step."""
    return Path(filename).suffix.lower() in _SUPPORTED or is_text_name(filename)


@dataclass(frozen=True)
class ExtractLimits:
    max_chars: int
    archive_max_files: int
    archive_max_bytes: int
    archive_max_ratio: float


def _result(status: str, error: str | None, text: str | None, meta: dict) -> dict:
    return {"status": status, "error": error, "text": text, "meta": meta}


def _truncate(text: str, max_chars: int, meta: dict) -> str:
    if len(text) > max_chars:
        meta["truncated"] = True
        return text[:max_chars]
    return text


def _extract_docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text:
                    parts.append(cell.text)
    return "\n".join(parts)


def _extract_pdf(path: Path) -> tuple[str, int]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text:
            pages.append(text)
    return "\n".join(pages), len(reader.pages)


def _extract_xlsx(path: Path, max_chars: int) -> str:
    # openpyxl validates the *file extension* when given a path, but workspace
    # files are stored as extension-less UUID blobs — read the bytes and hand
    # openpyxl a file-like object so it detects the format by content (BUG-026).
    from io import BytesIO

    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(path.read_bytes()), read_only=True, data_only=True)
    sheets = list(workbook.worksheets)
    if not sheets:
        workbook.close()
        return ""

    # First pass: collect bounded per-sheet text and dimensions so every sheet
    # gets a fair share of the character budget (BR-0018..0020: one huge first
    # sheet used to consume the whole limit, hiding all other tabs).
    raw_sheets: list[dict] = []
    for sheet in sheets:
        row_count = 0
        col_count = 0
        lines: list[str] = []
        stored_chars = 0
        # Keep a generous per-sheet ceiling while reading; the final fair-share
        # budget is applied after dimensions are known.
        read_cap = max(4_000, max_chars)
        for row in sheet.iter_rows(values_only=True):
            row_count += 1
            cells = [str(v) for v in row if v is not None]
            if not cells:
                continue
            col_count = max(col_count, len(row))
            if stored_chars < read_cap:
                line = "\t".join(cells)
                lines.append(line)
                stored_chars += len(line) + 1
        raw_sheets.append(
            {
                "name": sheet.title,
                "rows": row_count,
                "cols": col_count or (int(sheet.max_column or 0) if sheet.max_column else 0),
                "lines": lines,
            }
        )
    workbook.close()

    manifest = "Листы книги ({count}): {items}".format(
        count=len(raw_sheets),
        items="; ".join(
            f"{item['name']} ({item['rows']} строк × {max(1, item['cols'])} колонок)"
            for item in raw_sheets
        ),
    )
    count = max(1, len(raw_sheets))
    # Compact overview of every tab first: the chat context only keeps the
    # first ~20k chars of an attachment, so every sheet must be visible there
    # (not just in the full 200k extracted text).
    preview_width = max(40, min(220, (max_chars // 4) // count))
    overview_rows: list[str] = []
    for item in raw_sheets:
        preview = " | ".join(item["lines"][:3])
        if len(preview) > preview_width:
            preview = preview[:preview_width].rstrip() + "…"
        overview_rows.append(f"- {item['name']}: {preview or '(пусто)'}")
    overview = "Первые строки каждого листа:\n" + "\n".join(overview_rows)

    budget = max(800, max_chars - len(manifest) - len(overview) - 64)
    per_sheet_chars = max(160, budget // count)
    parts: list[str] = [manifest, overview]
    for item in raw_sheets:
        header = (
            f"\n=== Лист: {item['name']} "
            f"(строк: {item['rows']}, колонок: {max(1, item['cols'])}) ===\n"
        )
        allowance = max(80, per_sheet_chars - len(header) - 140)
        selected: list[str] = []
        used = 0
        for line in item["lines"]:
            if used + len(line) + 1 > allowance:
                break
            selected.append(line)
            used += len(line) + 1
        block = header + "\n".join(selected)
        if len(selected) < item["rows"]:
            block += (
                f"\n…показаны первые {len(selected)} из {item['rows']} строк; "
                f'полный лист читай через spreadsheet_read(sheet="{item["name"]}", range=...)'
            )
        parts.append(block)
    return "\n".join(parts)


def _decode_bytes(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def _extract_text_file(path: Path, max_chars: int) -> tuple[str, bool]:
    """Read a text file, capped so a huge source file cannot exhaust memory.

    UTF-8 uses at most 4 bytes per character, so reading ``(max_chars + 1) * 4``
    bytes always yields enough characters for the limit (or the whole file).
    """
    limit_bytes = (max_chars + 1) * 4
    with open(path, "rb") as handle:
        data = handle.read(limit_bytes)
    return _decode_bytes(data), len(data) >= limit_bytes


def _safe_zip_name(name: str) -> bool:
    """ZIP entry names must stay inside the archive: no absolute, no ``..``,
    no drive letters, no empty/whitespace-only segments."""
    if not name or ":" in name:
        return False
    normalized = name.replace("\\", "/")
    if normalized.startswith("/"):
        return False
    parts = normalized.split("/")
    return not any(part in ("", ".", "..") for part in parts)


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return bool(stat.S_ISLNK(mode)) if mode else False


def _extract_zip(path: Path, limits: ExtractLimits) -> dict:
    try:
        with zipfile.ZipFile(str(path)) as archive:
            infos = archive.infolist()
            if len(infos) > limits.archive_max_files:
                return _result("failed", "archive contains too many entries", None, {})
            total_uncompressed = sum(info.file_size for info in infos)
            total_compressed = sum(info.compress_size for info in infos)
            if total_uncompressed > limits.archive_max_bytes:
                return _result("failed", "archive expands beyond the size limit", None, {})
            if (
                total_compressed > 0
                and total_uncompressed / total_compressed > limits.archive_max_ratio
            ):
                return _result("failed", "archive compression ratio is suspicious", None, {})

            entries: list[str] = []
            entry_count = 0
            for info in infos:
                # Reject unsafe names before directory handling so a ".." or
                # absolute directory entry cannot be silently skipped.
                if not _safe_zip_name(info.filename):
                    return _result("failed", "archive contains an unsafe path", None, {})
                if info.is_dir():
                    continue
                if _is_zip_symlink(info):
                    return _result("failed", "archive contains a symlink", None, {})
                if Path(info.filename).suffix.lower() not in _ZIP_TEXT_EXTS:
                    continue
                data = archive.read(info)
                entries.append(f"--- {info.filename} ---\n{_decode_bytes(data)}")
                entry_count += 1
            text = "\n".join(entries)
    except (zipfile.BadZipFile, RuntimeError, OSError, KeyError):
        return _result("failed", "archive could not be parsed", None, {})
    return _result("ready", None, text, {"chars": len(text), "entries": entry_count})


def _archive_size_error(archive: zipfile.ZipFile, limits: ExtractLimits) -> str | None:
    infos = archive.infolist()
    if len(infos) > limits.archive_max_files:
        return "archive contains too many entries"
    total_uncompressed = sum(info.file_size for info in infos)
    total_compressed = sum(info.compress_size for info in infos)
    if total_uncompressed > limits.archive_max_bytes:
        return "archive expands beyond the size limit"
    if total_compressed > 0 and total_uncompressed / total_compressed > limits.archive_max_ratio:
        return "archive compression ratio is suspicious"
    return None


def _xml_text(data: bytes) -> str:
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(data, parser)
    return " ".join(part.strip() for part in root.itertext() if part.strip())


def _html_text(data: bytes) -> str:
    from lxml import html as lxml_html

    document = lxml_html.fromstring(data)
    return " ".join(document.text_content().split())


def _extract_odf(path: Path, limits: ExtractLimits) -> str:
    with zipfile.ZipFile(str(path)) as archive:
        error = _archive_size_error(archive, limits)
        if error:
            raise ValueError(error)
        data = archive.read("content.xml")
    return _xml_text(data)


def _extract_pptx(path: Path, limits: ExtractLimits) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(str(path)) as archive:
        error = _archive_size_error(archive, limits)
        if error:
            raise ValueError(error)
        slides = sorted(
            name
            for name in archive.namelist()
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        for name in slides:
            parts.append(_xml_text(archive.read(name)))
    return "\n".join(part for part in parts if part)


def _extract_epub(path: Path, limits: ExtractLimits) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(str(path)) as archive:
        error = _archive_size_error(archive, limits)
        if error:
            raise ValueError(error)
        for name in archive.namelist():
            if Path(name).suffix.lower() in (".xhtml", ".html", ".htm"):
                parts.append(_html_text(archive.read(name)))
    return "\n".join(part for part in parts if part)


def _extract_html(path: Path) -> str:
    return _html_text(path.read_bytes())


def _extract_rtf(path: Path) -> str:
    """Best-effort plain text out of RTF without external converters."""
    raw = _decode_bytes(path.read_bytes())
    raw = re.sub(r"\\'[0-9a-fA-F]{2}", " ", raw)
    raw = re.sub(r"\\u(-?\d+)\??", lambda match: chr(int(match.group(1)) % 65536), raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", raw)
    raw = re.sub(r"\{\\\*[^{}]*\}", " ", raw)
    raw = raw.replace("{", " ").replace("}", " ")
    return " ".join(raw.split())


def _run_converter(command: list[str], path: Path) -> str:
    """Run a legacy-format converter (antiword/catdoc) with a hard timeout."""
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell, path is a file id
        [*command, str(path)],
        capture_output=True,
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        raise ValueError("legacy converter failed")
    return _decode_bytes(completed.stdout)


def _extract_legacy_doc(path: Path) -> str:
    return _run_converter(["antiword", "-m", "UTF-8.txt"], path)


def _extract_legacy_xls(path: Path) -> str:
    return _run_converter(["xls2csv"], path)


def _extract_legacy_ppt(path: Path) -> str:
    return _run_converter(["catppt"], path)


def extract_file(path: Path, limits: ExtractLimits, filename: str | None = None) -> dict:
    """Extract text from ``path`` into a serialisable result dictionary.

    ``filename`` provides the logical extension for type detection when the
    on-disk path is an opaque identifier (the API stores files by UUID).
    """
    name = filename or path.name
    ext = Path(name).suffix.lower()
    if ext not in _SUPPORTED and not is_text_name(name):
        return _result(_RESULT_UNSUPPORTED, f"{ext or 'unknown'} format is not supported", None, {})
    try:
        if ext == _ZIP:
            return _extract_zip(path, limits)
        meta: dict = {}
        if ext == _PDF_TEXT:
            text, pages = _extract_pdf(path)
            meta["pages"] = pages
        elif ext == _DOCX_TEXT:
            text = _extract_docx(path)
        elif ext == _XLSX_TEXT:
            text = _extract_xlsx(path, limits.max_chars)
        elif ext == _PPTX_TEXT:
            text = _extract_pptx(path, limits)
        elif ext in _ODF_TEXT:
            text = _extract_odf(path, limits)
        elif ext == _EPUB_TEXT:
            text = _extract_epub(path, limits)
        elif ext == _RTF_TEXT:
            text = _extract_rtf(path)
        elif ext in _HTML_TEXT:
            text = _extract_html(path)
        elif ext == _DOC_TEXT:
            text = _extract_legacy_doc(path)
        elif ext == _XLS_TEXT:
            text = _extract_legacy_xls(path)
        elif ext == _PPT_TEXT:
            text = _extract_legacy_ppt(path)
        elif is_text_name(name):
            text, capped = _extract_text_file(path, limits.max_chars)
            if capped:
                meta["truncated"] = True
        else:
            return _result(_RESULT_UNSUPPORTED, f"{ext} format is not supported", None, {})
    except FileNotFoundError:
        return _result(_RESULT_UNSUPPORTED, f"{ext} converter is not installed", None, {})
    except Exception:  # any library/internal failure -> failed, not a crash
        return _result("failed", "the file could not be parsed", None, {})
    meta["chars"] = len(text)
    truncated = _truncate(text, limits.max_chars, meta)
    return _result("ready", None, truncated, meta)


def main() -> None:
    """Subprocess entry: argv = input_path output_path max_chars max_files max_bytes max_ratio."""
    input_path = Path(sys.argv[1])
    output_path = sys.argv[2]
    limits = ExtractLimits(
        max_chars=int(sys.argv[3]),
        archive_max_files=int(sys.argv[4]),
        archive_max_bytes=int(sys.argv[5]),
        archive_max_ratio=float(sys.argv[6]),
    )
    filename = sys.argv[7]
    result = extract_file(input_path, limits, filename)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    main()
