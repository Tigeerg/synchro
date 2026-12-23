from __future__ import annotations

import uuid
from io import BytesIO

import pytest

from app.models.chat import Conversation
from app.models.user import User
from app.services.chat import _resolve_skills, _tool_specs
from app.skills.handlers import (
    HANDLERS,
    SkillContext,
    SkillError,
    _build_docx,
    _build_html,
    _build_markdown,
    _build_pdf,
    _build_xlsx,
    _safe_filename,
    _verify_generated_file,
    doc_generate,
    get_handler,
)
from app.skills.registry import load_skills
from tests.conftest import register_second_user

# Validation failures (unknown format, oversized input) happen before any DB
# access, so a bare context is enough to exercise them.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)


async def _conversation(app, owner: dict) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


def _scratch_dir(app, tmp_path) -> str:
    """Point the app's workspace storage at a throwaway dir for this test."""
    scratch = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(scratch)
    return str(scratch)


# --- pure builders -------------------------------------------------------------


async def test_build_docx_returns_valid_docx() -> None:
    from docx import Document

    data = _build_docx("Отчёт", "Первая строка\n- Пункт один\n- Пункт два\n# Раздел")
    assert data[:2] == b"PK"  # DOCX is a zip container
    document = Document(BytesIO(data))  # opens cleanly with the library
    assert document.paragraphs[0].text == "Отчёт"


async def test_build_docx_renders_markdown_table_as_real_table() -> None:
    from docx import Document

    content = "Итоги:\n\n| Имя | Сумма |\n| --- | ---: |\n| Алиса | 100 |\n| Боб | 250 |\n\nКонец."
    document = Document(BytesIO(_build_docx("Отчёт", content)))
    assert len(document.tables) == 1
    table = document.tables[0]
    assert table.cell(0, 0).text == "Имя"
    assert table.cell(0, 1).text == "Сумма"
    assert table.cell(1, 1).text == "100"
    assert table.cell(2, 0).text == "Боб"
    assert any("Конец." in paragraph.text for paragraph in document.paragraphs)


async def test_build_pdf_renders_markdown_table() -> None:
    from pypdf import PdfReader

    content = "| Name | Sum |\n| --- | --- |\n| Alice | 100 |"
    data = _build_pdf("Report", content)
    reader = PdfReader(BytesIO(data))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Alice" in text
    assert "100" in text


async def test_build_xlsx_returns_valid_xlsx_with_bold_header() -> None:
    from openpyxl import load_workbook

    data = _build_xlsx("Имя\tСумма\nАлиса\t100\nБоб\t250")
    assert data[:2] == b"PK"
    workbook = load_workbook(BytesIO(data))
    sheet = workbook.active
    assert sheet.title == "Данные"
    assert sheet["A1"].value == "Имя"
    assert sheet["A1"].font.bold is True
    assert sheet["A2"].value == "Алиса"
    assert sheet["A2"].font.bold is not True


async def test_build_xlsx_supports_csv_delimiter() -> None:
    from openpyxl import load_workbook

    data = _build_xlsx("a,b\n1,2")
    workbook = load_workbook(BytesIO(data))
    assert workbook.active["B2"].value == "2"


async def test_build_xlsx_keeps_formula_like_text_literal_and_strips_control_chars() -> None:
    from openpyxl import load_workbook

    data = _build_xlsx("=SUM(A1:A2)\tbad\x01cell\n1\t2")
    workbook = load_workbook(BytesIO(data))
    sheet = workbook.active
    assert sheet["A1"].value == "=SUM(A1:A2)"
    assert sheet["A1"].data_type == "s"
    assert sheet["B1"].value == "badcell"


async def test_verify_generated_file_accepts_valid_and_rejects_corrupt() -> None:
    _verify_generated_file("docx", _build_docx("Отчёт", "Текст"))
    _verify_generated_file("xlsx", _build_xlsx("a\tb\n1\t2"))
    _verify_generated_file("pdf", _build_pdf("Отчёт", "Текст"))
    _verify_generated_file("markdown", _build_markdown("Отчёт", "Текст"))
    _verify_generated_file("html", _build_html("Отчёт", "<x>"))
    with pytest.raises(SkillError, match="целостности"):
        _verify_generated_file("docx", b"not a zip")
    with pytest.raises(SkillError, match="целостности"):
        _verify_generated_file("xlsx", b"not a zip")
    with pytest.raises(SkillError, match="целостности"):
        _verify_generated_file("pdf", b"not a pdf")
    with pytest.raises(SkillError, match="пуст"):
        _verify_generated_file("markdown", b"")


async def test_build_pdf_returns_valid_pdf() -> None:
    from pypdf import PdfReader

    data = _build_pdf("Документ", "Абзац первый\n- буллет")
    assert data.startswith(b"%PDF")
    reader = PdfReader(BytesIO(data))
    assert len(reader.pages) == 1


async def test_build_markdown_returns_utf8_with_bullets() -> None:
    data = _build_markdown("Отчёт", "Первый абзац\n- пункт один\n- пункт два")
    text = data.decode("utf-8")
    assert text.startswith("# Отчёт")
    assert "Первый абзац" in text
    assert "- пункт один" in text
    assert text.rstrip().endswith("- пункт два")


async def test_build_markdown_demotes_double_title() -> None:
    # A "# " in content must not produce two H1s competing with the title.
    data = _build_markdown("Заголовок", "# Раздел\n## Подраздел\ntext")
    text = data.decode("utf-8")
    assert text.startswith("# Заголовок")
    # The content "# Раздел" is demoted to a plain line (no H1 prefix).
    assert "\nРаздел\n" in text
    assert "## Подраздел" in text  # second-level heading kept as-is


async def test_build_html_returns_escaped_utf8_page() -> None:
    data = _build_html("Док", "Текст с <тег>\n- буллет & амперсанд")
    text = data.decode("utf-8")
    assert "<!DOCTYPE html>" in text
    assert "<title>Док</title>" in text
    assert "<h1>Док</h1>" in text
    assert "Текст с &lt;тег&gt;" in text
    assert "<li>буллет &amp; амперсанд</li>" in text


async def test_doc_generate_creates_downloadable_markdown(
    app, owner: dict, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await doc_generate(
        context,
        {"format": "markdown", "title": "Заметка", "content": "Строка\n- пункт"},
    )
    payload = result.payload
    assert payload is not None
    conv_id = str(context.conversation.id)
    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.content.decode("utf-8").startswith("# Заметка")


async def test_doc_generate_creates_downloadable_html(app, owner: dict, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await doc_generate(
        context,
        {"format": "html", "title": "Страница", "content": "Абзац\n- строка"},
    )
    payload = result.payload
    assert payload is not None
    conv_id = str(context.conversation.id)
    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert b"<!DOCTYPE html>" in response.content


# --- filename sanitisation ------------------------------------------------------


async def test_safe_filename_strips_paths_and_forces_extension() -> None:
    assert _safe_filename("t", "../../evil/name.docx", "docx") == "name.docx"
    assert "/" not in _safe_filename("t", "a/b\\c.xlsx", "xlsx")
    assert "\\" not in _safe_filename("t", "a/b\\c.xlsx", "xlsx")
    # Wrong extension is replaced by the format's extension.
    assert _safe_filename("t", "report.txt", "pdf") == "report.pdf"
    # Falls back to the title when no filename is provided.
    assert _safe_filename("Документ", None, "xlsx") == "Документ.xlsx"


# --- validation ----------------------------------------------------------------


async def test_doc_generate_rejects_unknown_format() -> None:
    with pytest.raises(SkillError, match="format"):
        await doc_generate(_CONTEXT, {"format": "csv", "title": "t", "content": "x"})


async def test_doc_generate_rejects_missing_required_args() -> None:
    with pytest.raises(SkillError, match="format"):
        await doc_generate(_CONTEXT, {"title": "t", "content": "x"})
    with pytest.raises(SkillError, match="title"):
        await doc_generate(_CONTEXT, {"format": "docx", "content": "x"})
    with pytest.raises(SkillError, match="content"):
        await doc_generate(_CONTEXT, {"format": "docx", "title": "t"})


async def test_doc_generate_rejects_oversized_content() -> None:
    with pytest.raises(SkillError, match="лимит"):
        await doc_generate(_CONTEXT, {"format": "docx", "title": "t", "content": "x" * 200_001})


async def test_doc_generate_rejects_too_many_xlsx_rows() -> None:
    rows = "\n".join(f"a{i}\tb{i}" for i in range(2001))
    with pytest.raises(SkillError, match="строк"):
        await doc_generate(_CONTEXT, {"format": "xlsx", "title": "t", "content": rows})


async def test_doc_generate_rejects_too_many_xlsx_columns() -> None:
    content = "\t".join(f"c{i}" for i in range(51))
    with pytest.raises(SkillError, match="столбцов"):
        await doc_generate(_CONTEXT, {"format": "xlsx", "title": "t", "content": content})


# --- registration ---------------------------------------------------------------


def test_doc_generate_is_registered_in_handler_map_and_catalog() -> None:
    assert "doc_generate" in HANDLERS
    assert get_handler("doc_generate") is doc_generate
    assert any(skill.key == "doc_generate" for skill in load_skills())


async def test_doc_generate_is_exposed_in_chat_tool_specs(app, owner: dict) -> None:
    context = await _conversation(app, owner)
    skills = _resolve_skills(context.conversation)
    assert any(skill.key == "doc_generate" for skill in skills)
    specs = _tool_specs(skills)
    assert any(spec.name == "doc_generate" for spec in specs)


# --- end-to-end: attachment created and downloaded ------------------------------


async def test_doc_generate_creates_downloadable_docx(app, owner: dict, client, tmp_path) -> None:
    from docx import Document

    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await doc_generate(
        context,
        {
            "format": "docx",
            "title": "План",
            "content": "Введение\n- пункт\n- пункт 2",
            "filename": "../../план.docx",
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["format"] == "docx"
    assert payload["filename"] == "план.docx"  # path traversal stripped
    assert payload["attachment_id"]
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"
    document = Document(BytesIO(response.content))  # opens with the library
    assert document.paragraphs[0].text == "План"
    from urllib.parse import quote

    assert quote("план.docx") in response.headers["content-disposition"]


async def test_doc_generate_creates_downloadable_pdf(app, owner: dict, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await doc_generate(
        context,
        {"format": "pdf", "title": "Отчёт", "content": "Текст отчёта\n- строка"},
    )
    payload = result.payload
    assert payload is not None
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")


async def test_doc_generate_attachment_is_conversation_scoped(
    app, owner: dict, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await doc_generate(
        context,
        {"format": "xlsx", "title": "Таблица", "content": "a\n1"},
    )
    payload = result.payload
    assert payload is not None

    # Another user must not reach the attachment (owner-scoped conversation).
    other = await register_second_user(client)
    # Registering a second user writes rows; build a fresh context for the check.
    async with app.state.db.session_factory() as session:
        other_user = await session.get(User, uuid.UUID(other["user"]["id"]))
        assert other_user is not None
        foreign = Conversation(user_id=other_user.id, title="Foreign", model="test-model")
        session.add(foreign)
        await session.commit()
        await session.refresh(foreign)
        foreign_id = str(foreign.id)

    response = await client.get(
        f"/api/v1/conversations/{foreign_id}/attachments/{payload['attachment_id']}/download",
        headers=other["headers"],
    )
    assert response.status_code == 404
