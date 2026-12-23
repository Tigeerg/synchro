from __future__ import annotations

import io
import stat
import zipfile
from pathlib import Path

import pytest

from app.services.document_extract import ExtractLimits, extract_file

DEFAULT = ExtractLimits(200_000, 100, 104_857_600, 100.0)


def make_pdf(text: str) -> bytes:
    """A tiny but valid single-page PDF with a text object."""
    stream = b"BT /F1 12 Tf 72 720 Td (" + text.encode("ascii") + b") Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def make_docx(text: str) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def make_xlsx(lines: list[list[str]]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    for row in lines:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def make_zip(entries: list[tuple[str, bytes]], symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            if name == symlink:
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue()


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _make_zip(tmp_path: Path, name: str, entries: dict[str, bytes]) -> Path:
    path = tmp_path / name
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as archive:
        for entry_name, data in entries.items():
            archive.writestr(entry_name, data)
    return path


def test_docx_extract_is_ready(tmp_path: Path) -> None:
    file = _write(tmp_path, "doc.docx", make_docx("Hello from DOCX"))
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Hello from DOCX" in result["text"]
    assert result["meta"]["chars"] > 0


def test_pdf_extract_is_ready(tmp_path: Path) -> None:
    file = _write(tmp_path, "doc.pdf", make_pdf("Report 2024"))
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Report 2024" in result["text"]
    assert result["meta"]["pages"] == 1


def test_xlsx_extract_is_ready(tmp_path: Path) -> None:
    file = _write(tmp_path, "sheet.xlsx", make_xlsx([["Name", "Value"], ["Alice", "42"]]))
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Alice" in result["text"] and "Name" in result["text"]


def test_xlsx_extract_from_extensionless_blob(tmp_path: Path) -> None:
    """BUG-026: workspace blobs are stored as extension-less UUIDs; openpyxl must
    still parse them (it validates the extension when given a path)."""
    file = _write(tmp_path, "blob-uuid", make_xlsx([["Name", "Value"], ["Alice", "42"]]))
    result = extract_file(file, DEFAULT, filename="sheet.xlsx")
    assert result["status"] == "ready"
    assert "Alice" in result["text"]


def test_xlsx_extract_lists_and_samples_every_sheet(tmp_path: Path) -> None:
    """A multi-sheet book must expose a sheet manifest and a fair sample of every
    tab instead of letting the first sheet consume the whole character budget."""
    from openpyxl import Workbook

    workbook = Workbook()
    first = workbook.active
    first.title = "Лист1"
    for index in range(1, 30):
        first.append([f"A{index}", "данные первого листа " * 3])
    for number in range(2, 5):
        sheet = workbook.create_sheet(f"Лист{number}")
        for index in range(1, 30):
            sheet.append([f"S{number}-{index}", "данные " * 3])
    buffer = io.BytesIO()
    workbook.save(buffer)
    file = _write(tmp_path, "book.xlsx", buffer.getvalue())

    result = extract_file(file, ExtractLimits(2000, 100, 104_857_600, 100.0))
    text = result["text"]
    assert "Листы книги (4)" in text
    for number in range(1, 5):
        assert f"Лист{number}" in text
    assert "A1" in text and "S2-1" in text and "S3-1" in text and "S4-1" in text
    assert "spreadsheet_read" in text


@pytest.mark.parametrize("ext", [".txt", ".md", ".csv"])
def test_text_extract_is_ready(tmp_path: Path, ext: str) -> None:
    file = _write(tmp_path, f"note{ext}", b"line one\nline two\n")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "line one" in result["text"]


@pytest.mark.parametrize("ext", [".json", ".yaml", ".ini", ".log"])
def test_more_text_formats_are_ready(tmp_path: Path, ext: str) -> None:
    file = _write(tmp_path, f"data{ext}", b"alpha: beta\ngamma: delta\n")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "alpha" in result["text"]


def test_html_text_is_extracted(tmp_path: Path) -> None:
    file = _write(
        tmp_path, "page.html", b"<html><body><h1>Title</h1><p>Hello world</p></body></html>"
    )
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Title" in result["text"] and "Hello world" in result["text"]


def test_rtf_text_is_extracted(tmp_path: Path) -> None:
    file = _write(tmp_path, "note.rtf", b"{\\rtf1\\ansi Hello \\b world\\b0 !}")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Hello" in result["text"] and "world" in result["text"]


def test_odt_text_is_extracted(tmp_path: Path) -> None:
    content = (
        b"<?xml version='1.0'?><office:document-content "
        b"xmlns:office='urn:oasis:names:tc:opendocument:xmlns:office:1.0' "
        b"xmlns:text='urn:oasis:names:tc:opendocument:xmlns:text:1.0'>"
        b"<office:body><office:text><text:p>Hello ODT</text:p>"
        b"</office:text></office:body></office:document-content>"
    )
    file = _make_zip(tmp_path, "doc.odt", {"content.xml": content})
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Hello ODT" in result["text"]


def test_pptx_text_is_extracted(tmp_path: Path) -> None:
    slide = (
        b"<?xml version='1.0'?><p:sld xmlns:p='http://schemas.openxmlformats.org/"
        b"presentationml/2006/main' xmlns:a='http://schemas.openxmlformats.org/"
        b"drawingml/2006/main'><p:cSld><p:spTree><p:sp><p:txBody>"
        b"<a:p><a:r><a:t>Slide title</a:t></a:r></a:p>"
        b"</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    file = _make_zip(tmp_path, "deck.pptx", {"ppt/slides/slide1.xml": slide})
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Slide title" in result["text"]


def test_epub_text_is_extracted(tmp_path: Path) -> None:
    chapter = b"<html><body><p>Chapter one</p></body></html>"
    file = _make_zip(tmp_path, "book.epub", {"OEBPS/ch1.xhtml": chapter})
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Chapter one" in result["text"]


def test_is_extractable_matches_supported_formats() -> None:
    from app.services.document_extract import is_extractable

    for name in ("a.odt", "b.pptx", "c.epub", "d.rtf", "e.html", "f.json", "g.yaml"):
        assert is_extractable(name), name
    for name in ("old.doc", "old.xls", "old.ppt"):
        assert is_extractable(name), name
    assert not is_extractable("image.png")


def test_legacy_doc_uses_converter(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from app.services import document_extract

    class Completed:
        returncode = 0
        stdout = b"Legacy document text"

    captured: dict[str, object] = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    file = _write(tmp_path, "old.doc", b"\xd0\xcf\x11\xe0 binary")
    result = document_extract.extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "Legacy document text" in result["text"]
    assert captured["argv"][0] == "antiword"


def test_legacy_xls_and_ppt_use_converters(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from app.services import document_extract

    class Completed:
        returncode = 0
        stdout = b"legacy output"

    def fake_run(argv, **kwargs):
        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    for name, _tool in (("old.xls", "xls2csv"), ("old.ppt", "catppt")):
        file = _write(tmp_path, name, b"\xd0\xcf\x11\xe0 binary")
        result = document_extract.extract_file(file, DEFAULT)
        assert result["status"] == "ready", name
        assert "legacy output" in result["text"]


def test_legacy_converter_missing_is_unsupported(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from app.services import document_extract

    def fake_run(argv, **kwargs):
        raise FileNotFoundError("antiword")

    monkeypatch.setattr(subprocess, "run", fake_run)
    file = _write(tmp_path, "old.doc", b"\xd0\xcf\x11\xe0 binary")
    result = document_extract.extract_file(file, DEFAULT)
    assert result["status"] == "unsupported"


def test_empty_text_file_is_ready(tmp_path: Path) -> None:
    file = _write(tmp_path, "empty.txt", b"")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert result["text"] == ""
    assert result["meta"]["chars"] == 0


def test_broken_pdf_fails(tmp_path: Path) -> None:
    file = _write(tmp_path, "broken.pdf", b"%PDF-1.4 not a real pdf")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "failed"
    assert result["error"]


def test_unsupported_extension_is_unsupported(tmp_path: Path) -> None:
    file = _write(tmp_path, "movie.mp4", b"\x00\x00")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "unsupported"


def test_rar_is_unsupported(tmp_path: Path) -> None:
    file = _write(tmp_path, "archive.rar", b"Rar!\x1a\x07")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "unsupported"


def test_zip_text_entries_concatenated(tmp_path: Path) -> None:
    data = make_zip([("a/readme.txt", b"alpha"), ("b.txt", b"beta")])
    file = _write(tmp_path, "bundle.zip", data)
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "alpha" in result["text"] and "beta" in result["text"]
    assert result["meta"]["entries"] == 2


def test_zip_dotdot_path_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("../../evil.txt", b"boom")])
    file = _write(tmp_path, "bad.zip", data)
    result = extract_file(file, DEFAULT)
    assert result["status"] == "failed"


def test_zip_absolute_path_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("/etc/passwd", b"boom")])
    file = _write(tmp_path, "bad.zip", data)
    result = extract_file(file, DEFAULT)
    assert result["status"] == "failed"


def test_zip_symlink_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("link.txt", b"target")], symlink="link.txt")
    file = _write(tmp_path, "link.zip", data)
    result = extract_file(file, DEFAULT)
    assert result["status"] == "failed"


def test_zip_unsafe_directory_name_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("../evil/", b"")])
    file = _write(tmp_path, "dirbad.zip", data)
    result = extract_file(file, DEFAULT)
    assert result["status"] == "failed"


def test_zip_too_many_entries_is_rejected(tmp_path: Path) -> None:
    data = make_zip([(f"f{i}.txt", b"x") for i in range(5)])
    file = _write(tmp_path, "many.zip", data)
    result = extract_file(file, ExtractLimits(200_000, 3, 10_485_760, 100.0))
    assert result["status"] == "failed"


def test_zip_expansion_byte_limit_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("big.txt", b"A" * 10_000)])
    file = _write(tmp_path, "big.zip", data)
    result = extract_file(file, ExtractLimits(200_000, 100, 1_000, 100.0))
    assert result["status"] == "failed"


def test_zip_suspicious_ratio_is_rejected(tmp_path: Path) -> None:
    data = make_zip([("bomb.txt", b"A" * 50_000)])
    file = _write(tmp_path, "bomb.zip", data)
    result = extract_file(file, ExtractLimits(200_000, 100, 10_485_760, 2.0))
    assert result["status"] == "failed"


def test_text_truncated_at_char_limit(tmp_path: Path) -> None:
    file = _write(tmp_path, "long.txt", b"x" * 10_000)
    result = extract_file(file, ExtractLimits(100, 100, 10_485_760, 100.0))
    assert result["status"] == "ready"
    assert len(result["text"]) == 100
    assert result["meta"]["truncated"] is True
