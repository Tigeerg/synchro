"""Mid-turn classification: continuation vs new branch."""

from __future__ import annotations

import uuid

import httpx

from app.models.chat import Conversation
from app.services.ai.base import ProviderResult
from app.services.classifier import _parse, classify_incoming


class JsonProvider:
    name = "json"

    def __init__(self, text: str) -> None:
        self._text = text

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        return ProviderResult(
            text=self._text, input_tokens=1, output_tokens=1, cost_rub=0.0, model=model
        )


class BoomProvider:
    name = "boom"

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        raise RuntimeError("provider down")


def _conversation() -> Conversation:
    return Conversation(user_id=uuid.uuid4(), model="test-model", title="Длинная задача")


def test_parse_variants() -> None:
    result = _parse('{"intent":"branch","branch_title":"Баг-репорт","confidence":0.9}')
    assert result.intent == "branch"
    assert result.branch_title == "Баг-репорт"
    assert result.confidence == 0.9

    # Fenced JSON is tolerated.
    fenced = _parse('```json\n{"intent":"continue","confidence":0.8}\n```')
    assert fenced.intent == "continue"

    # Garbage falls back to the safe queue decision.
    assert _parse("no idea").intent == "continue"
    assert _parse('{"intent":"weird"}').intent == "continue"


async def test_classify_uses_model_answer(app) -> None:
    provider = JsonProvider('{"intent":"branch","branch_title":"Ещё баг","confidence":0.92}')
    result = await classify_incoming(
        provider, app.state.settings, _conversation(), "вот ещё один баг", current_task="багфикс"
    )
    assert result.intent == "branch"
    assert result.branch_title == "Ещё баг"


async def test_classifier_failure_defaults_to_queue(app) -> None:
    result = await classify_incoming(BoomProvider(), app.state.settings, _conversation(), "текст")
    assert result.intent == "continue"
    assert result.confidence == 0.0


async def test_classify_endpoint(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    response = await client.post(
        f"/api/v1/conversations/{created.json()['id']}/classify-message",
        json={"message": "дополнительно учти ещё", "current_task": "отчёт"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] in {"continue", "branch"}
