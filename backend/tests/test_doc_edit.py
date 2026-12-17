"""DOCX/PDF document reading and editing skills (doc_read/doc_edit)."""

from __future__ import annotations

import hashlib
import uuid
import zipfile
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import _resolve_skills
from app.services.document_tools import (
    DOC_MAX_FILE_BYTES,
    DOC_MAX_PARAGRAPH_CHARS,
    DOC_MAX_TABLE_CELLS,
    DocumentTooLargeError,
    DocumentToolError,
    apply_document_ops_bytes,
    read_document_bytes,
    validate_document_extension,
)
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, resolve_file_path
from app.skills.handlers import (
    HANDLERS,
    SkillContext,
    SkillError,
    doc_edit,
    doc_read,
    get_handler,
)
from app.skills.registry import load_skills

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MIME = "application/pdf"


def _docx_bytes() -> bytes:
    document = Document()
    document.add_paragraph("Первый абзац")
    split = document.add_paragraph()
    split.add_run("Старый ")
    split.add_run("срок")
    split.add_run(" действия")
    document.add_paragraph("Пункт для правки", style="Heading 1")
    document.add_paragraph("Удалить меня")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Ячейка A"
    table.cell(1, 1).text = "Старый срок в таблице"
    section = document.sections[0]
    section.header.paragraphs[0].text = "Колонтитул"
    section.footer.paragraphs[0].text = "Старый срок в нижнем колонтитуле"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pdf_bytes(texts: list[str]) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    for text in texts:
        pdf.drawString(72, 720, text)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _pdf_texts(data: bytes) -> list[str]:
    reader = PdfReader(BytesIO(data))
    return [(page.extract_text() or "").strip() for page in reader.pages]


def _encrypted_pdf_bytes() -> bytes:
    plain = _pdf_bytes(["secret page"])
    reader = PdfReader(BytesIO(plain))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("secret-password")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


# --- reading --------------------------------------------------------------------


def test_read_docx_returns_paragraphs_tables_and_hash() -> None:
    data = _docx_bytes()
    parsed = read_document_bytes(data, "contract.docx")
    assert parsed["format"] == "docx"
    assert parsed["sha256"] == hashlib.sha256(data).hexdigest()
    assert parsed["paragraph_count"] == 4
    assert [p["index"] for p in parsed["paragraphs"]] == [0, 1, 2, 3]
    assert parsed["paragraphs"][0] == {
        "index": 0,
        "style": "Normal",
        "text": "Первый абзац",
    }
    assert parsed["paragraphs"][2]["style"] == "Heading 1"
    assert "Старый срок действия" in parsed["paragraphs"][1]["text"]
    assert parsed["tables"][0]["index"] == 0
    assert parsed["tables"][0]["rows"] == 2
    assert parsed["tables"][0]["cols"] == 2
    cells = {(c["row"], c["col"]): c["text"] for c in parsed["tables"][0]["cells"]}
    assert cells[(0, 0)] == "Ячейка A"
    assert cells[(1, 1)] == "Старый срок в таблице"


def test_read_docx_supports_start_limit_and_truncation() -> None:
    data = _docx_bytes()
    ranged = read_document_bytes(data, "contract.docx", start=1, limit=2)
    assert [p["index"] for p in ranged["paragraphs"]] == [1, 2]
    assert ranged["truncated"] is True  # paragraphs remain after the window

    long_doc = Document()
    long_doc.add_paragraph("x" * (DOC_MAX_PARAGRAPH_CHARS + 5))
    buffer = BytesIO()
    long_doc.save(buffer)
    parsed = read_document_bytes(buffer.getvalue(), "long.docx")
    assert len(parsed["paragraphs"][0]["text"]) == DOC_MAX_PARAGRAPH_CHARS
    assert parsed["truncated"] is True


def test_read_docx_truncates_large_table_cells() -> None:
    document = Document()
    document.add_paragraph("Таблица")
    document.add_table(rows=25, cols=20)  # 500 cells > 300
    buffer = BytesIO()
    document.save(buffer)
    parsed = read_document_bytes(buffer.getvalue(), "bigtable.docx")
    assert len(parsed["tables"][0]["cells"]) <= DOC_MAX_TABLE_CELLS
    assert parsed["truncated"] is True


def test_read_pdf_pages_and_page_text() -> None:
    data = _pdf_bytes(["Page one", "Page two", "Page three"])
    parsed = read_document_bytes(data, "doc.pdf")
    assert parsed["format"] == "pdf"
    assert parsed["page_count"] == 3
    extracted = [len(page.extract_text() or "") for page in PdfReader(BytesIO(data)).pages]
    assert parsed["pages"] == [
        {"page": 1, "chars": extracted[0]},
        {"page": 2, "chars": extracted[1]},
        {"page": 3, "chars": extracted[2]},
    ]
    assert all(item["chars"] > 0 for item in parsed["pages"])
    assert parsed["truncated"] is False

    page = read_document_bytes(data, "doc.pdf", page=2)
    assert page["page"] == 2
    assert "Page two" in page["text"]
    assert page["truncated"] is False

    with pytest.raises(DocumentToolError, match="вне диапазона"):
        read_document_bytes(data, "doc.pdf", page=9)


def test_read_pdf_rejects_encrypted_and_broken() -> None:
    with pytest.raises(DocumentToolError, match="парол"):
        read_document_bytes(_encrypted_pdf_bytes(), "locked.pdf")
    with pytest.raises(DocumentToolError, match="PDF"):
        read_document_bytes(b"%PDF-broken", "broken.pdf")


def test_validate_extensions_gives_actionable_hints() -> None:
    assert validate_document_extension("report.docx") == ".docx"
    assert validate_document_extension("report.pdf") == ".pdf"
    with pytest.raises(DocumentToolError, match="spreadsheet_read"):
        validate_document_extension("table.xlsx")
    with pytest.raises(DocumentToolError, match="макросы"):
        validate_document_extension("macro.docm")
    with pytest.raises(DocumentToolError, match="\\.docx"):
        validate_document_extension("old.doc")


def test_read_rejects_size_and_vba_zip_and_zip_bomb() -> None:
    with pytest.raises(DocumentTooLargeError, match="слишком большой"):
        read_document_bytes(b"x" * (DOC_MAX_FILE_BYTES + 1), "huge.docx")

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/vbaProject.bin", b"macro")
    with pytest.raises(DocumentToolError, match="макросы"):
        read_document_bytes(buffer.getvalue(), "macro.docx")

    bomb = BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 1_000_000)
    with pytest.raises(DocumentToolError, match="zip-бомба"):
        read_document_bytes(bomb.getvalue(), "bomb.docx")


# --- DOCX editing ---------------------------------------------------------------


def test_docx_replace_text_across_runs_table_and_header_footer() -> None:
    source = _docx_bytes()
    output, summary = apply_document_ops_bytes(
        source,
        "contract.docx",
        [
            {
                "op": "replace_text",
                "find": "Старый срок",
                "replace": "Новый срок",
                "expected_count": 3,
            }
        ],
    )
    document = Document(BytesIO(output))
    assert document.paragraphs[1].text == "Новый срок действия"
    assert document.paragraphs[2].style.name == "Heading 1"
    assert document.tables[0].cell(1, 1).text == "Новый срок в таблице"
    assert "Новый срок" in document.sections[0].footer.paragraphs[0].text
    assert summary["replacements"] == 3
    assert summary["results"] == [{"op": "replace_text", "replaced": 3}]
    # Source bytes untouched.
    assert Document(BytesIO(source)).paragraphs[1].text == "Старый срок действия"


def test_docx_replace_across_runs_keeps_other_run_formatting() -> None:
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("Префикс ")
    bold_match = paragraph.add_run("Старый")
    bold_match.bold = True
    paragraph.add_run(" срок и ")
    bold_tail = paragraph.add_run("жирный хвост")
    bold_tail.bold = True
    buffer = BytesIO()
    document.save(buffer)

    output, summary = apply_document_ops_bytes(
        buffer.getvalue(),
        "contract.docx",
        [{"op": "replace_text", "find": "Старый срок", "replace": "Новый срок"}],
    )
    assert summary["replacements"] == 1
    result = Document(BytesIO(output))
    result_paragraph = result.paragraphs[0]
    assert result_paragraph.text == "Префикс Новый срок и жирный хвост"
    runs = result_paragraph.runs
    assert any(run.bold and "Новый срок" in run.text for run in runs)
    assert any(run.bold and "жирный хвост" in run.text for run in runs)
    assert any("Префикс" in run.text and not run.bold for run in runs)


def test_docx_replace_text_expected_count_mismatch_aborts() -> None:
    with pytest.raises(DocumentToolError, match="ожидалось замен"):
        apply_document_ops_bytes(
            _docx_bytes(),
            "contract.docx",
            [
                {
                    "op": "replace_text",
                    "find": "Старый срок",
                    "replace": "Новый срок",
                    "expected_count": 99,
                }
            ],
        )


def test_docx_replace_text_all_false_and_validation() -> None:
    source = _docx_bytes()
    output, summary = apply_document_ops_bytes(
        source,
        "contract.docx",
        [{"op": "replace_text", "find": "Старый срок", "replace": "Новый", "all": False}],
    )
    assert summary["replacements"] == 1
    document = Document(BytesIO(output))
    assert "Новый" in document.paragraphs[1].text
    assert document.tables[0].cell(1, 1).text == "Старый срок в таблице"

    with pytest.raises(DocumentToolError, match="find"):
        apply_document_ops_bytes(
            source,
            "contract.docx",
            [{"op": "replace_text", "find": "", "replace": "x"}],
        )


def test_docx_paragraph_and_table_operations() -> None:
    output, summary = apply_document_ops_bytes(
        _docx_bytes(),
        "contract.docx",
        [
            {"op": "set_paragraph", "index": 0, "text": "Первый абзац изменён"},
            {
                "op": "insert_paragraph",
                "after_index": 0,
                "text": "Вставлен после",
                "style": "heading2",
            },
            {"op": "append_paragraph", "text": "Добавлен в конец", "style": "list_bullet"},
            {"op": "delete_paragraph", "index": 4},
            {"op": "set_table_cell", "table": 0, "row": 1, "col": 1, "text": "Новая ячейка"},
        ],
    )
    document = Document(BytesIO(output))
    texts = [p.text for p in document.paragraphs]
    assert texts[0] == "Первый абзац изменён"
    assert texts[1] == "Вставлен после"
    assert document.paragraphs[1].style.name == "Heading 2"
    assert texts[-1] == "Добавлен в конец"
    assert document.paragraphs[-1].style.name == "List Bullet"
    assert "Удалить меня" not in texts
    assert document.tables[0].cell(1, 1).text == "Новая ячейка"
    assert summary["paragraphs"] == len(texts)
    assert summary["tables"] == 1


def test_docx_edit_validation_errors() -> None:
    source = _docx_bytes()
    cases = [
        ({"op": "set_paragraph", "index": 99, "text": "x"}, "вне диапазона"),
        (
            {"op": "insert_paragraph", "after_index": 0, "before_index": 1, "text": "x"},
            "ровно один",
        ),
        (
            {"op": "append_paragraph", "text": "x", "style": "unknown_style"},
            "неизвестный стиль",
        ),
        ({"op": "delete_paragraph", "index": 99}, "вне диапазона"),
        ({"op": "set_table_cell", "table": 0, "row": 9, "col": 0, "text": "x"}, "вне диапазона"),
        ({"op": "set_table_cell", "table": 0, "row": 0, "col": 9, "text": "x"}, "вне диапазона"),
        ({"op": "set_table_cell", "table": 9, "row": 0, "col": 0, "text": "x"}, "вне диапазона"),
        ({"op": "unknown_op"}, "неизвестная операция"),
    ]
    for op, pattern in cases:
        with pytest.raises(DocumentToolError, match=pattern):
            apply_document_ops_bytes(source, "contract.docx", [op])
    with pytest.raises(DocumentToolError, match="макросы"):
        apply_document_ops_bytes(source, "contract.docm", [{"op": "append_paragraph", "text": "x"}])
    with pytest.raises(DocumentToolError, match="spreadsheet"):
        apply_document_ops_bytes(source, "table.xlsx", [{"op": "append_paragraph", "text": "x"}])
    with pytest.raises(DocumentToolError, match="ops"):
        apply_document_ops_bytes(source, "contract.docx", [])
    with pytest.raises(DocumentToolError, match="не более 50"):
        apply_document_ops_bytes(
            source,
            "contract.docx",
            [{"op": "append_paragraph", "text": "x"}] * 51,
        )


# --- PDF editing ----------------------------------------------------------------


def test_pdf_delete_rotate_reorder_and_merge(tmp_path) -> None:
    source = _pdf_bytes(["One", "Two", "Three"])
    original_hash = hashlib.sha256(source).hexdigest()

    deleted, summary = apply_document_ops_bytes(
        source, "doc.pdf", [{"op": "delete_pages", "pages": [2]}]
    )
    assert _pdf_texts(deleted) == ["One", "Three"]
    assert summary["pages"] == 2
    assert hashlib.sha256(source).hexdigest() == original_hash

    rotated, _ = apply_document_ops_bytes(
        source,
        "doc.pdf",
        [{"op": "rotate_pages", "pages": [1, 3], "degrees": 90}],
    )
    rotated_reader = PdfReader(BytesIO(rotated))
    assert [page.rotation for page in rotated_reader.pages] == [90, 0, 90]

    rotated_all, _ = apply_document_ops_bytes(
        source, "doc.pdf", [{"op": "rotate_pages", "degrees": 180}]
    )
    assert [page.rotation for page in PdfReader(BytesIO(rotated_all)).pages] == [180, 180, 180]

    reordered, _ = apply_document_ops_bytes(
        source, "doc.pdf", [{"op": "reorder_pages", "pages": [3, 1]}]
    )
    assert _pdf_texts(reordered) == ["Three", "One"]

    extra = tmp_path / "extra.pdf"
    extra.write_bytes(_pdf_bytes(["Four"]))
    extra_hash = hashlib.sha256(extra.read_bytes()).hexdigest()
    merged, merge_summary = apply_document_ops_bytes(
        source,
        "doc.pdf",
        [{"op": "merge_pdf", "file": "extra.pdf", "resolved_path": str(extra)}],
    )
    assert _pdf_texts(merged) == ["One", "Two", "Three", "Four"]
    assert merge_summary["results"][0] == {"op": "merge_pdf", "added_pages": 1}
    assert hashlib.sha256(extra.read_bytes()).hexdigest() == extra_hash


def test_pdf_edit_rejects_text_edits_and_bad_ops() -> None:
    source = _pdf_bytes(["One", "Two"])
    with pytest.raises(DocumentToolError, match="PDF|DOCX|doc_generate"):
        apply_document_ops_bytes(
            source,
            "doc.pdf",
            [{"op": "replace_text", "find": "One", "replace": "Two"}],
        )
    with pytest.raises(DocumentToolError, match="все страницы"):
        apply_document_ops_bytes(source, "doc.pdf", [{"op": "delete_pages", "pages": [1, 2]}])
    with pytest.raises(DocumentToolError, match="повтор"):
        apply_document_ops_bytes(source, "doc.pdf", [{"op": "reorder_pages", "pages": [1, 1]}])
    with pytest.raises(DocumentToolError, match="вне диапазона"):
        apply_document_ops_bytes(
            source, "doc.pdf", [{"op": "rotate_pages", "pages": [9], "degrees": 90}]
        )
    with pytest.raises(DocumentToolError, match="degrees"):
        apply_document_ops_bytes(
            source, "doc.pdf", [{"op": "rotate_pages", "pages": [1], "degrees": 45}]
        )
    with pytest.raises(DocumentToolError, match="парол"):
        apply_document_ops_bytes(
            _encrypted_pdf_bytes(), "locked.pdf", [{"op": "delete_pages", "pages": [1]}]
        )


# --- skills ---------------------------------------------------------------------


@pytest.fixture
async def fctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Docs", model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        yield context, hidden


async def _store(context: SkillContext, hidden, name: str, data: bytes, mime: str):
    return await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(data),
        name,
        mime,
        f"chat-{context.conversation.id}",
    )


async def test_doc_skills_registered_catalogued_and_always_available(app, owner, fctx) -> None:
    assert "doc_read" in HANDLERS
    assert "doc_edit" in HANDLERS
    assert get_handler("doc_read") is doc_read
    assert get_handler("doc_edit") is doc_edit
    by_key = {skill.key: skill for skill in load_skills()}
    assert by_key["doc_read"].danger == "safe"
    assert by_key["doc_edit"].danger == "confirm"
    for key in ("doc_read", "doc_edit"):
        assert by_key[key].trust == "platform"
        assert by_key[key].review_status == "reviewed"
        assert by_key[key].tier == "base"
    context, _hidden = fctx
    keys = {skill.key for skill in _resolve_skills(context.conversation)}
    assert {"doc_read", "doc_edit"} <= keys


async def test_doc_read_skill_reads_docx_and_pdf(fctx) -> None:
    context, hidden = fctx
    docx_data = _docx_bytes()
    await _store(context, hidden, "contract.docx", docx_data, DOCX_MIME)
    result = await doc_read(context, {"file": "contract.docx"})
    payload = result.payload
    assert payload is not None
    assert payload["format"] == "docx"
    assert payload["sha256"] == hashlib.sha256(docx_data).hexdigest()
    assert payload["paragraph_count"] == 4
    assert payload["tables"][0]["rows"] == 2

    pdf_data = _pdf_bytes(["Page one", "Page two"])
    await _store(context, hidden, "doc.pdf", pdf_data, PDF_MIME)
    pdf_result = await doc_read(context, {"file": "doc.pdf"})
    assert pdf_result.payload["page_count"] == 2
    page_result = await doc_read(context, {"file": "doc.pdf", "page": 2})
    assert "Page two" in page_result.payload["text"]

    with pytest.raises(SkillError, match="файл не найден"):
        await doc_read(context, {"file": "missing.docx"})


async def test_doc_edit_requires_confirm_and_preserves_source(fctx) -> None:
    context, hidden = fctx
    source = _docx_bytes()
    source_row = await _store(context, hidden, "contract.docx", source, DOCX_MIME)
    source_hash = hashlib.sha256(
        resolve_file_path(context.settings, source_row).read_bytes()
    ).hexdigest()

    with pytest.raises(SkillError, match="подтвержд"):
        await doc_edit(
            context,
            {
                "source": "contract.docx",
                "ops": [{"op": "replace_text", "find": "Первый", "replace": "Второй"}],
            },
        )

    result = await doc_edit(
        context,
        {
            "confirm": True,
            "source": "contract.docx",
            "filename": "Итог.docx",
            "ops": [
                {"op": "replace_text", "find": "Первый абзац", "replace": "Готово"},
                {"op": "set_table_cell", "table": 0, "row": 0, "col": 0, "text": "Ячейка"},
            ],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "Итог.docx"
    assert payload["format"] == "docx"
    assert payload["source"] == "contract.docx"
    assert payload["operations"] == 2
    assert payload["summary"]["replacements"] == 1

    stored_source = await context.session.get(WorkspaceFile, source_row.id)
    assert (
        hashlib.sha256(resolve_file_path(context.settings, stored_source).read_bytes()).hexdigest()
        == source_hash
    )

    from app.models.attachment import ConversationAttachment

    attachment = await context.session.get(
        ConversationAttachment, uuid.UUID(payload["attachment_id"])
    )
    assert attachment is not None
    result_row = await context.session.get(WorkspaceFile, attachment.file_id)
    assert result_row is not None
    assert result_row.name == "Итог.docx"
    edited = Document(BytesIO(resolve_file_path(context.settings, result_row).read_bytes()))
    assert edited.paragraphs[0].text == "Готово"
    assert edited.tables[0].cell(0, 0).text == "Ячейка"


async def test_doc_edit_pdf_and_merge_in_chat(fctx) -> None:
    context, hidden = fctx
    source = _pdf_bytes(["One", "Two"])
    await _store(context, hidden, "doc.pdf", source, PDF_MIME)
    extra = _pdf_bytes(["Three"])
    await _store(context, hidden, "extra.pdf", extra, PDF_MIME)

    result = await doc_edit(
        context,
        {
            "confirm": True,
            "source": "doc.pdf",
            "filename": "edited",
            "ops": [
                {"op": "rotate_pages", "pages": [1], "degrees": 90},
                {"op": "merge_pdf", "file": "extra.pdf"},
            ],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "edited.pdf"
    assert payload["format"] == "pdf"
    assert payload["summary"]["pages"] == 3

    from app.models.attachment import ConversationAttachment

    attachment = await context.session.get(
        ConversationAttachment, uuid.UUID(payload["attachment_id"])
    )
    row = await context.session.get(WorkspaceFile, attachment.file_id)
    data = resolve_file_path(context.settings, row).read_bytes()
    reader = PdfReader(BytesIO(data))
    assert len(reader.pages) == 3
    assert reader.pages[0].rotation == 90
    assert "Three" in (reader.pages[2].extract_text() or "")


async def test_doc_skills_reject_xlsx_macro_legacy_and_foreign(fctx) -> None:
    context, hidden = fctx
    await _store(context, hidden, "book.xlsx", b"PK", "application/octet-stream")
    with pytest.raises(SkillError, match="spreadsheet_read"):
        await doc_read(context, {"file": "book.xlsx"})
    with pytest.raises(SkillError, match="spreadsheet"):
        await doc_edit(
            context,
            {
                "confirm": True,
                "source": "book.xlsx",
                "ops": [{"op": "append_paragraph", "text": "x"}],
            },
        )

    await _store(context, hidden, "macro.docm", b"PK", "application/octet-stream")
    with pytest.raises(SkillError, match="макросы"):
        await doc_read(context, {"file": "macro.docm"})
    await _store(context, hidden, "contract.docx", _docx_bytes(), DOCX_MIME)
    with pytest.raises(SkillError, match="макросы"):
        await doc_edit(
            context,
            {
                "confirm": True,
                "source": "contract.docx",
                "filename": "out.docm",
                "ops": [{"op": "append_paragraph", "text": "x"}],
            },
        )

    await _store(context, hidden, "old.doc", b"legacy", "application/msword")
    with pytest.raises(SkillError, match="\\.docx"):
        await doc_read(context, {"file": "old.doc"})

    with pytest.raises(SkillError, match="исходный файл не найден"):
        await doc_edit(
            context,
            {
                "confirm": True,
                "source": "missing.docx",
                "ops": [{"op": "append_paragraph", "text": "x"}],
            },
        )

    with pytest.raises(SkillError, match="подтвержд"):
        await doc_edit(
            context,
            {"source": "contract.docx", "ops": [{"op": "append_paragraph", "text": "x"}]},
        )

    # A file from another chat/projectless namespace is not visible to this chat.
    other = Conversation(user_id=context.user.id, title="Other", model="test-model")
    context.session.add(other)
    await context.session.flush()
    await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(_docx_bytes()),
        "secret.docx",
        DOCX_MIME,
        f"chat-{other.id}",
    )
    await context.session.commit()
    with pytest.raises(SkillError, match="файл не найден"):
        await doc_read(context, {"file": "secret.docx"})
