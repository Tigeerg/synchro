"""Baseline user scenarios: simple chat, upload an image, ask about it, follow up.

Covers the incidents behind BUG-020 (AI did not see screenshots), BR-0035/0036
and the Flow follow-up incident (2.7.3): an image attached to an earlier user
message must still reach the model on the next turn.
"""

from __future__ import annotations

import httpx
import pytest

from tests.baseline.helpers import (
    TINY_PNG,
    ScriptedProvider,
    create_conversation,
    messages,
    provider_call_with_user_text,
    stream_text,
    streamed_text,
    upload_attachment,
)

pytestmark = pytest.mark.baseline


async def test_simple_question_gets_answer_and_history(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    provider = ScriptedProvider([{"text": "17 × 23 = 391."}])
    app.state.provider = provider
    conversation = await create_conversation(client, owner["headers"])

    events = await stream_text(client, owner["headers"], conversation["id"], "Сколько 17 × 23?")

    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"
    assert streamed_text(events) == "17 × 23 = 391."
    stored = await messages(client, owner["headers"], conversation["id"])
    assert [item["role"] for item in stored] == ["user", "assistant"]
    assert stored[1]["content"] == "17 × 23 = 391."
    # The model received the user's question and a non-empty tool catalog.
    stream_calls = [call for call in provider.calls if call.get("kind") == "stream"]
    assert stream_calls
    assert any(
        msg.role == "user" and "Сколько 17 × 23?" in msg.content
        for msg in stream_calls[0]["messages"]
    )
    assert stream_calls[0]["tools"]


async def test_image_question_and_followup_use_the_recent_photo(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    settings = app.state.settings
    previous_vision = settings.vision_models
    settings.vision_models = ["test-model"]
    provider = ScriptedProvider(
        [
            {"text": "На картинке красный квадрат."},
            {"text": "Красный."},
        ]
    )
    app.state.provider = provider
    try:
        conversation = await create_conversation(client, owner["headers"])
        uploaded = await upload_attachment(
            client, owner["headers"], conversation["id"], "red.png", TINY_PNG, "image/png"
        )
        assert uploaded["name"] == "red.png"

        first = await stream_text(
            client,
            owner["headers"],
            conversation["id"],
            "Что изображено на картинке? Назови цвет одним словом.",
        )
        assert first[-1][0] == "done"
        assert "красн" in streamed_text(first).lower()
        first_call = provider_call_with_user_text(provider, "Что изображено на картинке")
        first_user_images = [
            image for msg in first_call["messages"] if msg.role == "user" for image in msg.images
        ]
        assert first_user_images and first_user_images[-1].startswith("data:image/png;base64,")

        # No new attachment on the second turn: the photo from the previous
        # user message must still be visible to the model (2.7.3).
        second = await stream_text(
            client,
            owner["headers"],
            conversation["id"],
            "А теперь опиши цвет на фото выше одним словом.",
        )
        assert second[-1][0] == "done"
        assert streamed_text(second).strip() == "Красный."
        second_call = provider_call_with_user_text(provider, "фото выше")
        second_user_images = [
            image for msg in second_call["messages"] if msg.role == "user" for image in msg.images
        ]
        assert second_user_images and second_user_images[-1].startswith("data:image/png;base64,")
        stored = await messages(client, owner["headers"], conversation["id"])
        assert [item["role"] for item in stored] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
    finally:
        settings.vision_models = previous_vision
