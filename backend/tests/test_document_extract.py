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


@pytest.mark.parametrize("ext", [".txt", ".md", ".csv"])
def test_text_extract_is_ready(tmp_path: Path, ext: str) -> None:
    file = _write(tmp_path, f"note{ext}", b"line one\nline two\n")
    result = extract_file(file, DEFAULT)
    assert result["status"] == "ready"
    assert "line one" in result["text"]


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
