"""Baseline user scenarios: agent tools that create files without a project role.

Covers the plain-chat incident where create_chart/read_file were not offered
(2.7.13), and the "make a document and download it" flow.
"""

from __future__ import annotations

from io import BytesIO

import httpx
import pytest

from tests.baseline.helpers import (
    ScriptedProvider,
    create_conversation,
    list_attachments,
    make_tool_call,
    messages,
    parse_sse,
    stream_text,
)

pytestmark = pytest.mark.baseline


async def test_plain_chat_creates_chart_and_downloads_svg(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    provider = ScriptedProvider(
        [
            {
                "tool_calls": [
                    make_tool_call(
                        "chart-1",
                        "create_chart",
                        title="Средний рост, см",
                        chart_type="bar",
                        labels=["Страна A", "Страна B"],
                        series=[
                            {"name": "Мужчины", "values": [175, 170]},
                            {"name": "Женщины", "values": [162, 160]},
                        ],
                        y_label="см",
                    )
                ]
            },
            {"text": "График готов."},
        ]
    )
    app.state.provider = provider

    events = await stream_text(
        client, headers, conversation["id"], "Построй красивый график сравнения"
    )
    assert "error" not in [name for name, _ in events]
    tool_names = {tool.name for tool in provider.calls[0]["tools"]}
    assert {"create_chart", "read_file"} <= tool_names

    done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert any(item["skill"] == "create_chart" and item["status"] == "ok" for item in done)
    attachments = await list_attachments(client, headers, conversation["id"])
    charts = [item for item in attachments if item["name"].endswith(".svg")]
    assert charts, attachments
    downloaded = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{charts[0]['id']}/download",
        headers=headers,
    )
    assert downloaded.status_code == 200
    svg = downloaded.content.decode("utf-8", errors="ignore")
    assert "<svg" in svg and "Мужчины" in svg and "Женщины" in svg

    stored = await messages(client, headers, conversation["id"])
    assert stored[-1]["content"].startswith("График готов.")
    assert "Файлы:" in stored[-1]["content"]
    assert stored[-1]["steps"][0]["skill"] == "create_chart"


async def test_plain_chat_creates_downloadable_docx_and_honest_failure(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    provider = ScriptedProvider(
        [
            {
                "tool_calls": [
                    make_tool_call(
                        "doc-1",
                        "doc_generate",
                        format="docx",
                        title="План запуска",
                        content="1. Проверить договор\n2. Оплатить счёт",
                        filename="План запуска.docx",
                    )
                ]
            },
            {"text": "Файл «План запуска.docx» готов и приложен."},
        ]
    )
    app.state.provider = provider

    events = await stream_text(
        client, headers, conversation["id"], "Сделай Word-документ с планом запуска"
    )
    assert "error" not in [name for name, _ in events]
    attachments = await list_attachments(client, headers, conversation["id"])
    docs = [item for item in attachments if item["name"].endswith(".docx")]
    assert docs, attachments
    downloaded = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{docs[0]['id']}/download",
        headers=headers,
    )
    assert downloaded.status_code == 200
    assert downloaded.content[:2] == b"PK"
    from docx import Document

    document = Document(BytesIO(downloaded.content))
    assert any("Проверить договор" in paragraph.text for paragraph in document.paragraphs)


async def test_tool_error_is_reported_honestly_to_the_model(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    provider = ScriptedProvider(
        [
            {"tool_calls": [make_tool_call("bad-1", "read_file", path="missing.txt")]},
            {"text": "Файл missing.txt не найден — проверьте имя."},
        ]
    )
    app.state.provider = provider

    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "Прочитай missing.txt"},
        headers=headers,
    )
    assert response.status_code == 200
    events = parse_sse(response.text)
    tool_done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert tool_done and tool_done[0]["status"] == "error"
    second_round_tool_msgs = [
        msg
        for msg in provider.calls[1]["messages"]
        if msg.role == "tool" and msg.name == "read_file"
    ]
    assert second_round_tool_msgs
    assert (
        "не найден" in second_round_tool_msgs[-1].content.lower()
        or "ошибка" in second_round_tool_msgs[-1].content.lower()
    )
    stored = await messages(client, headers, conversation["id"])
    assert stored[-1]["role"] == "assistant"
