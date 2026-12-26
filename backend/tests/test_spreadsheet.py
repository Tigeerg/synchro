"""Spreadsheet viewer (T1) and spreadsheet skills (T2) tests."""

from __future__ import annotations

import hashlib
import uuid
import zipfile
from io import BytesIO

import httpx
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font

from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import _resolve_skills
from app.services.file_versions import _BytesStream
from app.services.spreadsheet import (
    SHEET_READ_MAX_CELLS,
    SpreadsheetError,
    SpreadsheetTooLargeError,
    apply_ops_bytes,
    parse_cell_address,
    parse_range_address,
    parse_sheet_bytes,
    validate_sheet_name,
)
from app.services.workspace import create_file, resolve_file_path
from app.skills.handlers import (
    HANDLERS,
    SkillContext,
    SkillError,
    get_handler,
    spreadsheet_edit,
    spreadsheet_read,
)
from app.skills.registry import load_skills
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Данные"
    sheet["A1"] = "Имя"
    sheet["B1"] = "Сумма"
    sheet["A2"] = "Алиса"
    sheet["B2"] = 100
    sheet["A3"] = "Боб"
    sheet["B3"] = 250
    sheet["C3"] = "=SUM(B2:B3)"
    sheet.merge_cells("A4:B4")
    sheet["A4"] = "Итого"
    sheet["A2"].comment = Comment("Заметка к ячейке", "tester")
    sheet["A1"].font = Font(bold=True)
    sheet["B2"].number_format = "0.00"
    sheet.column_dimensions["A"].width = 24
    other = workbook.create_sheet("Сводка")
    other["A1"] = 42
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --- pure parsing ---------------------------------------------------------------


def test_parse_xlsx_returns_sheets_cells_formulas_merged_comments_styles() -> None:
    data = _workbook_bytes()
    parsed = parse_sheet_bytes(data, "report.xlsx")
    assert parsed["format"] == "xlsx"
    assert parsed["truncated"] is False
    assert [sheet["name"] for sheet in parsed["sheets"]] == ["Данные", "Сводка"]

    sheet = parsed["sheets"][0]
    assert sheet["rows"] == 4
    assert sheet["cols"] == 3
    assert sheet["merged_ranges"] == ["A4:B4"]
    assert sheet["column_widths"]["A"] == 24
    assert sheet["comments"] == [{"address": "A2", "text": "Заметка к ячейке"}]

    cells = {cell["address"]: cell for cell in sheet["cells"]}
    assert cells["A1"]["value"] == "Имя"
    assert cells["A1"]["bold"] is True
    assert cells["B2"]["value"] == 100
    assert cells["B2"]["type"] == "number"
    assert cells["B2"]["number_format"] == "0.00"
    assert cells["C3"]["formula"] == "=SUM(B2:B3)"
    assert cells["C3"]["value"] is None
    assert cells["C3"]["type"] == "formula"
    assert cells["C3"]["computed_value"] == 350
    assert cells["C3"]["computed_status"] == "ok"

    summary = parsed["sheets"][1]
    assert summary["name"] == "Сводка"
    assert summary["cells"][0]["address"] == "A1"
    assert summary["cells"][0]["value"] == 42


def test_parse_sheet_with_named_sheet_and_range() -> None:
    parsed = parse_sheet_bytes(_workbook_bytes(), "report.xlsx", sheet="Сводка", cell_range="A1:A1")
    assert [sheet["name"] for sheet in parsed["sheets"]] == ["Сводка"]
    assert parsed["sheets"][0]["cells"][0]["value"] == 42
    with pytest.raises(SpreadsheetError, match="лист не найден"):
        parse_sheet_bytes(_workbook_bytes(), "report.xlsx", sheet="Нет")


def test_parse_xlsx_computes_formula_preview_values_for_whole_sheet() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = 10
    sheet["A2"] = 20
    sheet["B1"] = "=SUM(A1:A2)"
    sheet["B2"] = '=IF(B1>25,"да","нет")'
    sheet["B3"] = "=ROUND(A2/3,2)"
    sheet["B4"] = "=1/0"
    sheet["B5"] = "=VLOOKUP(A1,A1:B3,2,FALSE)"
    sheet["B6"] = "=B7+1"
    sheet["B7"] = "=B6+1"
    buffer = BytesIO()
    workbook.save(buffer)
    parsed = parse_sheet_bytes(buffer.getvalue(), "formulas.xlsx")
    cells = {cell["address"]: cell for cell in parsed["sheets"][0]["cells"]}
    assert cells["B1"]["formula"] == "=SUM(A1:A2)"
    assert cells["B1"]["value"] is None
    assert cells["B1"]["computed_value"] == 30
    assert cells["B1"]["computed_status"] == "ok"
    assert cells["B2"]["computed_value"] == "да" and cells["B2"]["computed_status"] == "ok"
    assert cells["B3"]["computed_value"] == 6.67 and cells["B3"]["computed_status"] == "ok"
    assert cells["B4"]["computed_value"] is None and cells["B4"]["computed_status"] == "error"
    assert cells["B5"]["computed_value"] is None
    assert cells["B5"]["computed_status"] == "unsupported"
    assert cells["B6"]["computed_value"] is None and cells["B6"]["computed_status"] == "error"
    assert cells["B7"]["computed_value"] is None and cells["B7"]["computed_status"] == "error"
    assert all(
        cell.get("computed_value") is None and cell.get("computed_status") is None
        for cell in cells.values()
        if cell["formula"] is None
    )

    # A requested range is still computed against the whole sheet.
    ranged = parse_sheet_bytes(buffer.getvalue(), "formulas.xlsx", cell_range="B1:B1")
    range_cell = ranged["sheets"][0]["cells"][0]
    assert range_cell["address"] == "B1"
    assert range_cell["computed_value"] == 30


def test_parse_xlsx_truncates_large_sheets() -> None:
    parsed = parse_sheet_bytes(
        _workbook_bytes(), "report.xlsx", max_sheets=1, max_rows=2, max_cols=2, max_cells=2
    )
    assert parsed["truncated"] is True
    assert [sheet["name"] for sheet in parsed["sheets"]] == ["Данные"]
    sheet = parsed["sheets"][0]
    assert sheet["truncated"] is True
    assert sheet["rows"] == 2
    assert sheet["cols"] == 2
    assert len(sheet["cells"]) <= 2


def test_parse_xlsx_cell_limit_is_global_across_sheets() -> None:
    parsed = parse_sheet_bytes(_workbook_bytes(), "report.xlsx", max_cells=2)
    assert parsed["truncated"] is True
    assert [sheet["name"] for sheet in parsed["sheets"]] == ["Данные", "Сводка"]
    total_cells = sum(len(sheet["cells"]) for sheet in parsed["sheets"])
    assert total_cells == 2
    assert parsed["sheets"][1]["truncated"] is True
    assert parsed["sheets"][1]["cells"] == []


def test_parse_csv_handles_delimiters_quotes_and_encoding() -> None:
    csv_bytes = 'имя;сумма\n"Иванов, И.";1200\nПетров;300\n'.encode("cp1251")
    parsed = parse_sheet_bytes(csv_bytes, "отчёт.csv")
    assert parsed["format"] == "csv"
    sheet = parsed["sheets"][0]
    assert sheet["name"] == "отчёт"
    cells = {cell["address"]: cell["value"] for cell in sheet["cells"]}
    assert cells["A1"] == "имя"
    assert cells["A2"] == "Иванов, И."
    assert cells["B3"] == "300"


def test_csv_truncates_rows_and_cells() -> None:
    data = b"a,b\n1,2\n3,4\n"
    parsed = parse_sheet_bytes(data, "small.csv", max_rows=2, max_cols=1, max_cells=2)
    sheet = parsed["sheets"][0]
    assert sheet["truncated"] is True
    assert sheet["rows"] <= 2
    assert len(sheet["cells"]) <= 2


def test_parse_rejects_non_table_and_macro_extensions() -> None:
    with pytest.raises(SpreadsheetError, match="макросы не поддерживаем"):
        parse_sheet_bytes(b"PK\x03\x04", "book.xlsm")
    with pytest.raises(SpreadsheetError, match="\\.xls"):
        parse_sheet_bytes(b"anything", "old.xls")
    with pytest.raises(SpreadsheetError, match="поддерживаются только"):
        parse_sheet_bytes(b"hello", "notes.txt")


def test_parse_rejects_size_limit() -> None:
    with pytest.raises(SpreadsheetTooLargeError, match="слишком большой"):
        parse_sheet_bytes(b"x" * (10 * 1024 * 1024 + 1), "huge.csv")


def test_parse_rejects_vba_project_inside_xlsx() -> None:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/vbaProject.bin", b"macro")
    with pytest.raises(SpreadsheetError, match="макросы не поддерживаем"):
        parse_sheet_bytes(buffer.getvalue(), "macro.xlsx")


def test_address_and_sheet_name_validation() -> None:
    assert parse_cell_address("b2") == (2, 2)
    assert parse_range_address("A1:C3") == (1, 1, 3, 3)
    for bad in ("1A", "A0", "A1:B2", "", None):
        with pytest.raises(SpreadsheetError):
            parse_cell_address(bad)
    with pytest.raises(SpreadsheetError):
        parse_range_address("B2:A1")
    assert validate_sheet_name("  Отчёт  ") == "Отчёт"
    for bad in ("", "x" * 32, "a/b", "bad:name", "'start"):
        with pytest.raises(SpreadsheetError):
            validate_sheet_name(bad)


# --- pure editing ---------------------------------------------------------------


def test_create_new_workbook_with_values_formulas_styles_sheets() -> None:
    output, summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "set_cell", "cell": "A1", "value": "Товар"},
            {"op": "set_cell", "cell": "B1", "value": 10},
            {"op": "set_formula", "cell": "B2", "formula": "=SUM(B1*2)"},
            {"op": "set_style", "range": "A1:B1", "bold": True, "fill": "#FFEEAA"},
            {"op": "add_sheet", "name": "Итого"},
            {"op": "rename_sheet", "sheet": "Лист1", "name": "Данные"},
            {"op": "set_column_width", "sheet": "Данные", "column": "B", "width": 30},
            {"op": "merge_cells", "sheet": "Итого", "range": "A1:B2"},
            {"op": "set_cell", "sheet": "Итого", "cell": "A1", "value": "Всего"},
        ],
    )
    assert output[:2] == b"PK"
    assert summary["operations"] == 9
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Данные", "Итого"]
    sheet = workbook["Данные"]
    assert sheet["A1"].value == "Товар"
    assert sheet["B1"].value == 10
    assert sheet["B2"].value == "=SUM(B1*2)"
    assert sheet["A1"].font.bold is True
    assert sheet["B1"].font.bold is True
    assert sheet["A1"].fill.fill_type == "solid"
    assert sheet["A1"].fill.start_color.rgb == "FFFFEEAA"
    assert sheet.column_dimensions["B"].width == 30
    assert str(next(iter(workbook["Итого"].merged_cells.ranges))) == "A1:B2"
    assert workbook["Итого"]["A1"].value == "Всего"


def test_edit_existing_workbook_keeps_source_bytes_untouched() -> None:
    source = _workbook_bytes()
    original_hash = hashlib.sha256(source).hexdigest()
    output, _summary = apply_ops_bytes(
        source,
        "report.xlsx",
        [
            {"op": "set_cell", "sheet": "Данные", "cell": "D2", "value": 5},
            {"op": "set_formula", "sheet": "Данные", "cell": "D3", "formula": "=SUM(B2:B3)"},
            {"op": "set_style", "sheet": "Данные", "cell": "B2", "italic": True},
        ],
    )
    assert hashlib.sha256(source).hexdigest() == original_hash
    assert output != source
    original = load_workbook(BytesIO(source), data_only=False)
    assert "D2" not in original["Данные"]
    edited = load_workbook(BytesIO(output), data_only=False)
    assert edited["Данные"]["D2"].value == 5
    assert edited["Данные"]["D3"].value == "=SUM(B2:B3)"
    assert edited["Данные"]["B2"].font.italic is True
    # No VBA project is ever written into the result.
    with zipfile.ZipFile(BytesIO(output)) as archive:
        names = [name.lower() for name in archive.namelist()]
    assert not any(name.endswith("vbaproject.bin") for name in names)


def test_edit_rejects_macros_and_invalid_operations() -> None:
    with pytest.raises(SpreadsheetError, match="макросы"):
        apply_ops_bytes(
            _workbook_bytes(), "book.xlsm", [{"op": "set_cell", "cell": "A1", "value": 1}]
        )
    with pytest.raises(SpreadsheetError, match="\\.xls"):
        apply_ops_bytes(
            _workbook_bytes(),
            "book.xls",
            [{"op": "set_cell", "cell": "A1", "value": 1}],
        )
    with pytest.raises(SpreadsheetError, match="внешние ссылки"):
        apply_ops_bytes(
            None,
            None,
            [{"op": "set_formula", "cell": "A1", "formula": "=[Other.xlsx]Sheet1!A1"}],
        )
    with pytest.raises(SpreadsheetError, match="внешние ссылки"):
        apply_ops_bytes(
            None,
            None,
            [{"op": "set_formula", "cell": "A1", "formula": "='http://x'!A1"}],
        )
    with pytest.raises(SpreadsheetError, match="WEBSERVICE|DDE|сетевые|внешние ссылки"):
        apply_ops_bytes(
            None,
            None,
            [{"op": "set_formula", "cell": "A1", "formula": '=WEBSERVICE("http://x")'}],
        )
    with pytest.raises(SpreadsheetError, match="WEBSERVICE|DDE|сетевые"):
        apply_ops_bytes(
            None,
            None,
            [{"op": "set_formula", "cell": "A1", "formula": '=DDE("x", "y")'}],
        )
    with pytest.raises(SpreadsheetError, match="адрес"):
        apply_ops_bytes(None, None, [{"op": "set_cell", "cell": "ZZZ1", "value": 1}])
    with pytest.raises(SpreadsheetError, match="set_formula"):
        apply_ops_bytes(None, None, [{"op": "set_cell", "cell": "A1", "value": "=1+1"}])
    with pytest.raises(SpreadsheetError, match="имя листа"):
        apply_ops_bytes(None, None, [{"op": "add_sheet", "name": "x" * 32}])
    with pytest.raises(SpreadsheetError, match="ops"):
        apply_ops_bytes(None, None, [])
    with pytest.raises(SpreadsheetError, match="не более 50"):
        apply_ops_bytes(None, None, [{"op": "set_cell", "cell": "A1", "value": 1}] * 51)
    with pytest.raises(SpreadsheetError, match="неизвестная операция"):
        apply_ops_bytes(None, None, [{"op": "delete_everything"}])
    with pytest.raises(SpreadsheetError, match="управляющие символы"):
        apply_ops_bytes(None, None, [{"op": "set_cell", "cell": "A1", "value": "bad\x00value"}])
    with pytest.raises(SpreadsheetError, match="формула должна начинаться"):
        apply_ops_bytes(None, None, [{"op": "set_formula", "cell": "A1", "formula": "SUM(A1)"}])
    with pytest.raises(SpreadsheetError):
        apply_ops_bytes(
            None,
            None,
            [{"op": "set_style", "cell": "A1", "align": "diagonal"}],
        )
    with pytest.raises(SpreadsheetError):
        apply_ops_bytes(
            _workbook_bytes(),
            "report.xlsx",
            [{"op": "merge_cells", "range": "A4:B5"}],
        )


# --- API /sheet -----------------------------------------------------------------


async def _upload(
    client: httpx.AsyncClient, headers: dict, project_id: str, name: str, data: bytes
) -> dict:
    response = await client.post(
        f"/api/v1/projects/{project_id}/files",
        files={"file": (name, data, XLSX_MIME)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_attachment_sheet_endpoint_and_ownership(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    row = await _upload(client, owner["headers"], project["id"], "report.xlsx", _workbook_bytes())
    attached = await client.post(
        f"/api/v1/conversations/{conversation['id']}/attachments",
        json={"file_id": row["id"]},
        headers=owner["headers"],
    )
    assert attached.status_code == 201, attached.text
    attachment_id = attached.json()["id"]
    url = f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/sheet"

    response = await client.get(url, headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == "report.xlsx"
    assert body["format"] == "xlsx"
    assert [sheet["name"] for sheet in body["sheets"]] == ["Данные", "Сводка"]
    first = body["sheets"][0]
    cells = {cell["address"]: cell for cell in first["cells"]}
    assert cells["C3"]["formula"] == "=SUM(B2:B3)"
    assert first["merged_ranges"] == ["A4:B4"]
    assert first["comments"][0]["text"] == "Заметка к ячейке"

    other = await register_second_user(client)
    foreign = await client.get(url, headers=other["headers"])
    assert foreign.status_code == 404


async def test_sheet_endpoint_rejects_non_table_and_too_large(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    row = await _upload(client, owner["headers"], project["id"], "notes.txt", b"plain text")
    attached = await client.post(
        f"/api/v1/conversations/{conversation['id']}/attachments",
        json={"file_id": row["id"]},
        headers=owner["headers"],
    )
    attachment_id = attached.json()["id"]
    url = f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/sheet"
    assert (await client.get(url, headers=owner["headers"])).status_code == 422


async def test_project_file_sheet_endpoint(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "report.xlsx", _workbook_bytes())
    url = f"/api/v1/projects/{project['id']}/files/{row['id']}/sheet"
    response = await client.get(url, headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["sheets"][0]["cells"][0]["address"] == "A1"

    other = await register_second_user(client)
    assert (await client.get(url, headers=other["headers"])).status_code == 404

    text_row = await _upload(client, owner["headers"], project["id"], "notes.txt", b"plain")
    text_url = f"/api/v1/projects/{project['id']}/files/{text_row['id']}/sheet"
    assert (await client.get(text_url, headers=owner["headers"])).status_code == 422


async def test_sheet_endpoint_rejects_too_large_file(
    client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "report.xlsx", _workbook_bytes())
    monkeypatch.setattr("app.services.spreadsheet_runner.SHEET_MAX_FILE_BYTES", 10)
    url = f"/api/v1/projects/{project['id']}/files/{row['id']}/sheet"
    response = await client.get(url, headers=owner["headers"])
    assert response.status_code == 413


# --- skills ---------------------------------------------------------------------


@pytest.fixture
async def fctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Tables", model="test-model")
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


async def _store_xlsx(context: SkillContext, hidden, name: str, data: bytes):
    return await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(data),
        name,
        XLSX_MIME,
        f"chat-{context.conversation.id}",
    )


async def test_spreadsheet_skills_registered_and_catalogued() -> None:
    assert "spreadsheet_read" in HANDLERS
    assert "spreadsheet_edit" in HANDLERS
    assert get_handler("spreadsheet_read") is spreadsheet_read
    assert get_handler("spreadsheet_edit") is spreadsheet_edit
    by_key = {skill.key: skill for skill in load_skills()}
    assert by_key["spreadsheet_read"].danger == "safe"
    assert by_key["spreadsheet_edit"].danger == "confirm"
    for key in ("spreadsheet_read", "spreadsheet_edit"):
        assert by_key[key].trust == "platform"
        assert by_key[key].review_status == "reviewed"
        assert by_key[key].tier == "base"


async def test_spreadsheet_skills_are_always_available(app, owner: dict) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        keys = {skill.key for skill in _resolve_skills(conversation)}
    assert {"spreadsheet_read", "spreadsheet_edit"} <= keys


async def test_spreadsheet_read_returns_cells_formulas_and_hash(fctx) -> None:
    context, hidden = fctx
    data = _workbook_bytes()
    await _store_xlsx(context, hidden, "report.xlsx", data)

    result = await spreadsheet_read(context, {"file": "report.xlsx"})
    payload = result.payload
    assert payload is not None
    assert payload["sheets"] == ["Данные", "Сводка"]
    assert payload["sheet"] == "Данные"
    assert payload["sha256"] == hashlib.sha256(data).hexdigest()
    cells = {cell["address"]: cell for cell in payload["cells"]}
    assert cells["B2"]["value"] == 100
    assert cells["C3"]["formula"] == "=SUM(B2:B3)"
    assert cells["C3"]["computed_value"] == 350
    assert cells["C3"]["computed_status"] == "ok"
    assert payload["merged"] == ["A4:B4"]

    ranged = await spreadsheet_read(
        context, {"file": "report.xlsx", "sheet": "Сводка", "range": "A1:A1"}
    )
    assert ranged.payload["sheets"] == ["Данные", "Сводка"]
    assert ranged.payload["sheet"] == "Сводка"
    assert ranged.payload["cells"][0]["address"] == "A1"
    assert ranged.payload["cells"][0]["value"] == 42

    with pytest.raises(SkillError, match="лист не найден"):
        await spreadsheet_read(context, {"file": "report.xlsx", "sheet": "Нет"})
    with pytest.raises(SkillError, match="недопустимый диапазон"):
        await spreadsheet_read(context, {"file": "report.xlsx", "range": "bad"})
    with pytest.raises(SkillError, match="файл не найден"):
        await spreadsheet_read(context, {"file": "missing.xlsx"})


async def test_spreadsheet_read_truncates_to_cell_limit(fctx) -> None:
    context, hidden = fctx
    workbook = Workbook()
    sheet = workbook.active
    for row in range(1, 160):
        for col in range(1, 50):
            sheet.cell(row=row, column=col, value=row * col)
    buffer = BytesIO()
    workbook.save(buffer)
    await _store_xlsx(context, hidden, "big.xlsx", buffer.getvalue())

    result = await spreadsheet_read(context, {"file": "big.xlsx"})
    assert result.payload["truncated"] is True
    assert result.payload["sheet_truncated"] is True
    assert len(result.payload["cells"]) == SHEET_READ_MAX_CELLS


async def test_spreadsheet_read_supports_large_row_ranges(fctx) -> None:
    context, hidden = fctx
    workbook = Workbook()
    sheet = workbook.active
    for row in range(1, 1501):
        sheet.cell(row=row, column=1, value=row)
    buffer = BytesIO()
    workbook.save(buffer)
    await _store_xlsx(context, hidden, "rows.xlsx", buffer.getvalue())

    result = await spreadsheet_read(context, {"file": "rows.xlsx", "range": "A1:A1500"})
    assert result.payload["truncated"] is False
    assert len(result.payload["cells"]) == 1500
    assert result.payload["cells"][-1]["value"] == 1500


async def test_spreadsheet_read_rejects_xlsm(fctx) -> None:
    context, hidden = fctx
    await _store_xlsx(context, hidden, "macro.xlsm", _workbook_bytes())
    with pytest.raises(SkillError, match="макросы"):
        await spreadsheet_read(context, {"file": "macro.xlsm"})


async def test_spreadsheet_edit_requires_confirm(fctx) -> None:
    context, _hidden = fctx
    with pytest.raises(SkillError, match="подтвержд"):
        await spreadsheet_edit(
            context,
            {"ops": [{"op": "set_cell", "cell": "A1", "value": 1}]},
        )


async def test_spreadsheet_edit_creates_new_xlsx_and_keeps_source(fctx) -> None:
    context, hidden = fctx
    source = _workbook_bytes()
    source_row = await _store_xlsx(context, hidden, "report.xlsx", source)
    source_hash = hashlib.sha256(
        resolve_file_path(context.settings, source_row).read_bytes()
    ).hexdigest()

    result = await spreadsheet_edit(
        context,
        {
            "confirm": True,
            "source": "report.xlsx",
            "filename": "Итоги.xlsx",
            "ops": [
                {"op": "set_formula", "sheet": "Данные", "cell": "D2", "formula": "=SUM(B2:B3)"},
                {"op": "set_style", "sheet": "Данные", "cell": "A1", "bold": True},
                {"op": "add_sheet", "name": "Новый"},
            ],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "Итоги.xlsx"
    assert payload["source"] == "report.xlsx"
    assert [item["name"] for item in payload["sheets"]] == ["Данные", "Сводка", "Новый"]

    # The source file on disk was not modified.
    stored_source = await context.session.get(WorkspaceFile, source_row.id)
    assert (
        hashlib.sha256(resolve_file_path(context.settings, stored_source).read_bytes()).hexdigest()
        == source_hash
    )

    # The result is a real downloadable .xlsx with the formula stored as text.
    from app.models.attachment import ConversationAttachment

    attachment = await context.session.get(
        ConversationAttachment, uuid.UUID(payload["attachment_id"])
    )
    assert attachment is not None
    result_row = await context.session.get(WorkspaceFile, attachment.file_id)
    assert result_row is not None
    assert result_row.name == "Итоги.xlsx"
    result_bytes = resolve_file_path(context.settings, result_row).read_bytes()
    workbook = load_workbook(BytesIO(result_bytes), data_only=False)
    assert workbook["Данные"]["D2"].value == "=SUM(B2:B3)"
    assert workbook["Данные"]["A1"].font.bold is True
    assert "Новый" in workbook.sheetnames


async def test_spreadsheet_edit_creates_new_workbook_without_source(fctx) -> None:
    context, _hidden = fctx
    result = await spreadsheet_edit(
        context,
        {
            "confirm": True,
            "filename": "смета",
            "ops": [
                {"op": "set_cell", "cell": "A1", "value": "Статья"},
                {"op": "set_cell", "cell": "B1", "value": "Сумма"},
                {"op": "set_formula", "cell": "B3", "formula": "=SUM(B2:B2)"},
            ],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "смета.xlsx"
    assert payload["source"] is None
    from app.models.attachment import ConversationAttachment

    attachment = await context.session.get(
        ConversationAttachment, uuid.UUID(payload["attachment_id"])
    )
    row = await context.session.get(WorkspaceFile, attachment.file_id)
    assert row is not None
    workbook = load_workbook(
        BytesIO(resolve_file_path(context.settings, row).read_bytes()), data_only=False
    )
    assert workbook.sheetnames == ["Лист1"]
    assert workbook["Лист1"]["A1"].value == "Статья"
    assert workbook["Лист1"]["B3"].value == "=SUM(B2:B2)"


async def test_spreadsheet_edit_rejects_macro_and_bad_input(fctx) -> None:
    context, hidden = fctx
    await _store_xlsx(context, hidden, "macro.xlsm", _workbook_bytes())
    with pytest.raises(SkillError, match="макросы"):
        await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "macro.xlsm",
                "ops": [{"op": "set_cell", "cell": "A1", "value": 1}],
            },
        )
    with pytest.raises(SkillError, match="макросы"):
        await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "result.xlsm",
                "ops": [{"op": "set_cell", "cell": "A1", "value": 1}],
            },
        )
    with pytest.raises(SkillError, match="ops"):
        await spreadsheet_edit(context, {"confirm": True, "ops": []})
    with pytest.raises(SkillError, match="адрес"):
        await spreadsheet_edit(
            context,
            {"confirm": True, "ops": [{"op": "set_cell", "cell": "bad", "value": 1}]},
        )


def test_new_workbook_explicit_sheet_name_replaces_empty_default() -> None:
    output, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "set_cell", "sheet": "Бюджет", "cell": "A1", "value": "Статья"},
            {"op": "set_cell", "sheet": "Бюджет", "cell": "B1", "value": "План"},
        ],
    )
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    assert workbook.active.title == "Бюджет"
    assert workbook["Бюджет"]["A1"].value == "Статья"


def test_new_workbook_add_sheet_reuses_empty_default() -> None:
    output, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "add_sheet", "name": "Бюджет"},
            {"op": "set_cell", "sheet": "Бюджет", "cell": "A1", "value": "Статья"},
            {"op": "set_column_width", "sheet": "Бюджет", "column": "A", "width": 20},
        ],
    )
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    assert workbook.active.title == "Бюджет"
    assert workbook["Бюджет"]["A1"].value == "Статья"
    assert workbook["Бюджет"].column_dimensions["A"].width == 20


def test_new_workbook_drops_empty_default_after_other_sheet_filled() -> None:
    output, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "add_sheet", "name": "Данные"},
            {"op": "set_cell", "cell": "A1", "value": "Статья"},
            {"op": "set_cell", "sheet": "Данные", "cell": "A1", "value": "Факт"},
        ],
    )
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Данные"]
    assert workbook.active.title == "Данные"


def test_existing_book_drops_stray_empty_default_sheet_and_activates_real_one() -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    budget = workbook.active
    budget.title = "Бюджет"
    budget["A1"] = "Статья"
    workbook.create_sheet("Лист1")
    workbook.active = workbook.index(workbook["Лист1"])
    buffer = BytesIO()
    workbook.save(buffer)

    output, summary = apply_ops_bytes(
        buffer.getvalue(),
        "budget.xlsx",
        [{"op": "set_cell", "sheet": "Бюджет", "cell": "B1", "value": "План"}],
    )
    result = load_workbook(BytesIO(output), data_only=False)
    assert result.sheetnames == ["Бюджет"]
    assert result.active.title == "Бюджет"
    assert result["Бюджет"]["B1"].value == "План"
    assert [item["name"] for item in summary["sheets"]] == ["Бюджет"]


def test_operation_keys_tolerate_model_typos() -> None:
    output, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "rename_sheet", "sheet": "Sheet1", "nameе": "Бюджет"},
            {"op": "set_cell", "sheet ": "Бюджет", "cell": "A1", "value": "Статья"},
            {"op": "set_cell", "sheet": "Бюджет", "cell": "B1", "value": 10},
            {"op": "set_formula", "sheet": "Бюджет", "cell": "B2", "formula=": "=SUM(B1:10)"},
            {
                "op": "set_cell",
                "sheet": "Бюджет",
                "cell": "C1",
                "value": 30,
                "formula formula": "=B1*2",
            },
        ],
    )
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    sheet = workbook["Бюджет"]
    assert sheet["A1"].value == "Статья"
    assert sheet["B2"].value == "=SUM(B1:10)"
    assert sheet["C1"].value == 30


def test_rename_sheet_accepts_aliases_and_single_sheet_default() -> None:
    output, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "rename_sheet", "old_name": "Лист1", "new_name": "Бюджет"},
            {"op": "set_cell", "sheet": "Бюджет", "cell": "A1", "value": "Статья"},
        ],
    )
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    assert workbook["Бюджет"]["A1"].value == "Статья"

    output_without_sheet, _summary = apply_ops_bytes(
        None,
        None,
        [
            {"op": "rename_sheet", "name": ["Бюджет"]},
            {"op": "set_cell", "sheet": "Бюджет", "cell": "A1", "value": "Статья"},
        ],
    )
    workbook = load_workbook(BytesIO(output_without_sheet), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    assert workbook["Бюджет"]["A1"].value == "Статья"
