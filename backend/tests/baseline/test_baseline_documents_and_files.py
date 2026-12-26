"""Baseline user scenarios: upload documents, view extracted text, download,
folders, rename/move and chat isolation (BUG-001/003/017/023/026/028/031/033–037,
BR-0015/0017–0019/0024–0027/0032–0034).
"""

from __future__ import annotations

from io import BytesIO

import httpx
import pytest

from tests.baseline.helpers import (
    ScriptedProvider,
    create_conversation,
    list_attachments,
    make_docx,
    make_pdf,
    make_xlsx,
    messages,
    stream_text,
    upload_attachment,
    wait_extractions,
)

pytestmark = pytest.mark.baseline


async def test_upload_documents_view_text_and_download_original(
    client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    files = [
        (
            "report.txt",
            "Кодовое слово: ФЕНИКС-42. Контакт: test@example.com".encode(),
            "text/plain",
        ),
        (
            "plan.docx",
            make_docx("Проект Альфа: запуск 10 мая"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("report.pdf", make_pdf("Annual Report 2024"), "application/pdf"),
        (
            "budget.xlsx",
            make_xlsx([["Статья", "План"], ["Аренда", 120000]]),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ]
    for name, data, mime in files:
        uploaded = await upload_attachment(client, headers, conv_id, name, data, mime)
        assert uploaded["name"] == name
    await wait_extractions()

    attachments = {item["name"]: item for item in await list_attachments(client, headers, conv_id)}
    assert set(attachments) == {"report.txt", "plan.docx", "report.pdf", "budget.xlsx"}
    assert all(item["extract_status"] == "ready" for item in attachments.values())

    expected_text = {
        "report.txt": "ФЕНИКС-42",
        "plan.docx": "Проект Альфа",
        "report.pdf": "Annual Report 2024",
        "budget.xlsx": "Аренда",
    }
    for name, needle in expected_text.items():
        attachment = attachments[name]
        text = await client.get(
            f"/api/v1/conversations/{conv_id}/attachments/{attachment['id']}/text",
            headers=headers,
        )
        assert text.status_code == 200, text.text
        assert needle in text.text

    # Original file is downloadable byte-for-byte.
    txt_attachment = attachments["report.txt"]
    downloaded = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{txt_attachment['id']}/download",
        headers=headers,
    )
    assert downloaded.status_code == 200
    assert downloaded.content == files[0][1]


async def test_document_text_reaches_model_context(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    await upload_attachment(
        client,
        headers,
        conversation["id"],
        "secret.txt",
        "Кодовое слово документа: ЗУРБАГАН-77".encode(),
        "text/plain",
    )
    await wait_extractions()
    provider = ScriptedProvider([{"text": "Кодовое слово — ЗУРБАГАН-77."}])
    app.state.provider = provider

    events = await stream_text(
        client, headers, conversation["id"], "Какое кодовое слово в документе?"
    )
    assert events[-1][0] == "done"
    all_content = "\n".join(msg.content for msg in provider.calls[0]["messages"])
    assert "ЗУРБАГАН-77" in all_content
    stored = await messages(client, headers, conversation["id"])
    assert stored[-1]["content"] == "Кодовое слово — ЗУРБАГАН-77."


async def test_chat_files_upload_folder_move_rename_download_delete(
    client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    first = await upload_attachment(client, headers, conv_id, "notes.txt", "первый файл".encode())
    second = await upload_attachment(client, headers, conv_id, "other.txt", "второй файл".encode())

    created = await client.post(
        f"/api/v1/conversations/{conv_id}/folders",
        json={"folder": "Отчёты"},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    moved = await client.patch(
        f"/api/v1/conversations/{conv_id}/files/{first['file_id']}",
        json={"folder": "Отчёты"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["path"] == "Отчёты/notes.txt"

    renamed = await client.patch(
        f"/api/v1/conversations/{conv_id}/files/{first['file_id']}",
        json={"name": "итог.txt"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["path"] == "Отчёты/итог.txt"

    items = await list_attachments(client, headers, conv_id)
    paths = {item["path"] for item in items}
    assert "Отчёты/итог.txt" in paths
    assert any(item["path"].endswith("/.keep") for item in items)
    assert second["file_id"]

    gone = await client.delete(
        f"/api/v1/conversations/{conv_id}/files/{first['file_id']}", headers=headers
    )
    assert gone.status_code == 204
    remaining = await list_attachments(client, headers, conv_id)
    assert all(item["file_id"] != first["file_id"] for item in remaining)


async def test_chat_files_are_isolated_between_projectless_chats(
    client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    chat_a = await create_conversation(client, headers)
    chat_b = await create_conversation(client, headers)
    secret = await upload_attachment(
        client, headers, chat_a["id"], "secret.txt", "чужой секрет".encode()
    )

    assert await list_attachments(client, headers, chat_b["id"]) == []

    wrong_chat = await client.get(
        f"/api/v1/conversations/{chat_b['id']}/attachments/{secret['id']}/download",
        headers=headers,
    )
    assert wrong_chat.status_code == 404

    foreign_move = await client.patch(
        f"/api/v1/conversations/{chat_b['id']}/files/{secret['file_id']}",
        json={"folder": "x"},
        headers=headers,
    )
    assert foreign_move.status_code == 404

    own_download = await client.get(
        f"/api/v1/conversations/{chat_a['id']}/attachments/{secret['id']}/download",
        headers=headers,
    )
    assert own_download.status_code == 200
    assert own_download.content == "чужой секрет".encode()


async def test_spreadsheet_edit_after_approval_creates_downloadable_xlsx(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openpyxl import load_workbook

    from tests.baseline.helpers import make_tool_call

    headers = owner["headers"]
    monkeypatch.setattr(
        app.state.settings,
        "auto_approve_skills",
        [k for k in app.state.settings.auto_approve_skills if k != "spreadsheet_edit"],
    )
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    provider = ScriptedProvider(
        [
            {
                "tool_calls": [
                    make_tool_call(
                        "sheet-1",
                        "spreadsheet_edit",
                        filename="budget.xlsx",
                        ops=[
                            {"op": "set_cell", "sheet": "Бюджет", "cell": "A1", "value": "Статья"},
                            {"op": "set_cell", "sheet": "Бюджет", "cell": "B1", "value": "План"},
                            {"op": "set_cell", "sheet": "Бюджет", "cell": "A2", "value": "Аренда"},
                            {"op": "set_cell", "sheet": "Бюджет", "cell": "B2", "value": 120000},
                            {
                                "op": "set_formula",
                                "sheet": "Бюджет",
                                "cell": "B3",
                                "formula": "=SUM(B2:B2)",
                            },
                            {"op": "set_style", "sheet": "Бюджет", "range": "A1:B1", "bold": True},
                            {
                                "op": "set_column_width",
                                "sheet": "Бюджет",
                                "column": "A",
                                "width": 22,
                            },
                        ],
                    )
                ]
            },
            {"text": "Ожидаю подтверждения."},
        ]
    )
    app.state.provider = provider
    events = await stream_text(client, headers, conv_id, "Сделай таблицу Excel budget.xlsx")
    done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert done and done[-1]["skill"] == "spreadsheet_edit"
    assert done[-1]["status"] == "pending", done[-1]
    pending_id = done[-1]["pending_tool_id"]

    resolved = await client.post(
        f"/api/v1/conversations/{conv_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "approved"

    items = await list_attachments(client, headers, conv_id)
    books = [item for item in items if item["name"] == "budget.xlsx"]
    assert books, items
    downloaded = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{books[0]['id']}/download",
        headers=headers,
    )
    assert downloaded.status_code == 200
    workbook = load_workbook(BytesIO(downloaded.content), data_only=False)
    assert "Бюджет" in workbook.sheetnames
    sheet = workbook["Бюджет"]
    assert sheet["A1"].value == "Статья"
    assert sheet["B2"].value == 120000
    assert sheet["B3"].value == "=SUM(B2:B2)"
    assert sheet["A1"].font.bold is True
    assert sheet.column_dimensions["A"].width == 22


async def test_doc_edit_after_approval_creates_new_docx_and_keeps_source(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from docx import Document

    from tests.baseline.helpers import make_tool_call

    headers = owner["headers"]
    monkeypatch.setattr(
        app.state.settings,
        "auto_approve_skills",
        [k for k in app.state.settings.auto_approve_skills if k != "doc_edit"],
    )
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    source = await upload_attachment(
        client,
        headers,
        conv_id,
        "contract.docx",
        make_docx("Старый срок поставки — 10 дней."),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    provider = ScriptedProvider(
        [
            {
                "tool_calls": [
                    make_tool_call(
                        "doc-1",
                        "doc_edit",
                        source="contract.docx",
                        filename="contract-new.docx",
                        ops=[
                            {
                                "op": "replace_text",
                                "find": "Старый срок",
                                "replace": "Новый срок",
                            }
                        ],
                    )
                ]
            },
            {"text": "Ожидаю подтверждения."},
        ]
    )
    app.state.provider = provider
    events = await stream_text(client, headers, conv_id, "Замени в договоре срок на новый")
    done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert done and done[-1]["skill"] == "doc_edit"
    assert done[-1]["status"] == "pending", done[-1]
    pending_id = done[-1]["pending_tool_id"]

    resolved = await client.post(
        f"/api/v1/conversations/{conv_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    items = await list_attachments(client, headers, conv_id)
    edited = [item for item in items if item["name"] == "contract-new.docx"]
    assert edited, items
    download = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{edited[0]['id']}/download",
        headers=headers,
    )
    assert download.status_code == 200
    text = "\n".join(p.text for p in Document(BytesIO(download.content)).paragraphs)
    assert "Новый срок" in text

    original = next(item for item in items if item["id"] == source["id"])
    original_download = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{original['id']}/download",
        headers=headers,
    )
    original_text = "\n".join(
        p.text for p in Document(BytesIO(original_download.content)).paragraphs
    )
    assert "Старый срок" in original_text
