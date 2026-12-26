"""Shared helpers for the simple baseline functional suite.

The suite is intentionally written in product terms (upload -> ask -> view ->
download -> delete), not internal service calls, so a failure points to a broken
user scenario. It derives from the BR/BUG reports in docs/10-changelog/bugs.md.
"""

from __future__ import annotations

import base64
import io
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from app.services.ai.base import (
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)

# A real tiny PNG (1x1) so vision/file checks see an image/png attachment.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lY0cNwAAAABJRU5ErkJggg=="
)


class ScriptedProvider:
    """Deterministic stand-in for a model.

    Each item of ``script`` describes one stream round:
      {"text": "..."} and/or {"tool_calls": [ToolCall(...)]}
    Extra info about the exact messages/tools the model saw is stored in
    ``self.calls`` so the test can assert inputs without mocking internals.
    """

    name = "baseline-scripted"

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    def _next(self) -> dict[str, Any]:
        index = min(len(self.calls) - 1, len(self.script) - 1)
        return self.script[max(index, 0)]

    async def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.calls.append(
            {
                "kind": "stream",
                "messages": list(messages),
                "model": model,
                "tools": list(tools),
            }
        )
        step = self._next()
        if step.get("reasoning"):
            yield ProviderChunk(reasoning=str(step["reasoning"]), model=model)
        if step.get("text"):
            yield ProviderChunk(text=str(step["text"]), model=model)
        if step.get("tool_calls"):
            yield ProviderChunk(tool_calls=tuple(step["tool_calls"]), model=model)
        yield ProviderChunk(
            input_tokens=int(step.get("input_tokens", 12)),
            output_tokens=int(step.get("output_tokens", 6)),
            cost_rub=float(step.get("cost_rub", 0.02)),
            model=model,
            finish_reason="stop",
        )

    async def complete(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResult:
        self.calls.append(
            {
                "kind": "complete",
                "messages": list(messages),
                "model": model,
                "tools": list(tools),
            }
        )
        step = self._next()
        return ProviderResult(
            text=str(step.get("complete_text", step.get("text", "Готово."))),
            input_tokens=5,
            output_tokens=3,
            cost_rub=0.01,
            model=model,
        )


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        event_name = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data += line.removeprefix("data:").strip()
        if event_name and data:
            events.append((event_name, json.loads(data)))
    return events


async def create_conversation(
    client: httpx.AsyncClient, headers: dict[str, str], *, model: str = "test-model"
) -> dict[str, Any]:
    response = await client.post("/api/v1/conversations", json={"model": model}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def stream_text(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    conversation_id: str,
    content: str,
) -> list[tuple[str, dict[str, Any]]]:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def streamed_text(events: list[tuple[str, dict[str, Any]]]) -> str:
    return "".join(str(data.get("text") or "") for name, data in events if name == "delta")


async def messages(
    client: httpx.AsyncClient, headers: dict[str, str], conversation_id: str
) -> list[dict[str, Any]]:
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def upload_attachment(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    conversation_id: str,
    name: str,
    data: bytes,
    mime: str = "text/plain",
) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/attachments/upload",
        files={"file": (name, data, mime)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def list_attachments(
    client: httpx.AsyncClient, headers: dict[str, str], conversation_id: str
) -> list[dict[str, Any]]:
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/attachments", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def wait_extractions() -> None:
    from app.services.workspace_extract import wait_for_scheduled_extractions

    await wait_for_scheduled_extractions()


def make_docx(text: str) -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pdf(text: str) -> bytes:
    """A tiny valid one-page PDF with plain ASCII text (see test_document_extract)."""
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
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def make_xlsx(rows: list[list[Any]], sheet_title: str = "Бюджет") -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_title
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def make_tool_call(call_id: str, tool_name: str, /, **arguments: Any) -> ToolCall:
    return ToolCall(
        id=call_id,
        name=tool_name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


def provider_call_with_user_text(provider: ScriptedProvider, needle: str) -> dict[str, Any]:
    """Find the provider stream call whose latest user message contains ``needle``."""
    for call in reversed(provider.calls):
        if call.get("kind") != "stream":
            continue
        user_messages = [msg for msg in call["messages"] if msg.role == "user"]
        if user_messages and needle in user_messages[-1].content:
            return call
    raise AssertionError(f"provider did not see user text: {needle!r}")
