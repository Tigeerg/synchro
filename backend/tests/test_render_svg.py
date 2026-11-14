from __future__ import annotations

import uuid

import pytest

from app.models.chat import Conversation
from app.models.user import User
from app.skills.handlers import SkillContext, SkillError, render_svg

_OK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
    '<rect x="10" y="10" width="80" height="40" fill="#cbf1d8"/>'
    '<text x="50" y="35" font-size="12">A</text></svg>'
)


async def _conversation(app, owner: dict) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )


def _scratch_dir(app, tmp_path) -> None:
    app.state.settings.workspace_dir = str(tmp_path / "workspace")


async def test_render_svg_rejects_script_and_external_refs() -> None:
    ctx = SkillContext(session=None, user=None, conversation=None)  # type: ignore[arg-type]
    with pytest.raises(SkillError):
        await render_svg(ctx, {"svg": "<svg><script>alert(1)</script></svg>"})
    with pytest.raises(SkillError):
        await render_svg(ctx, {"svg": '<svg><image href="http://x/y.png"/></svg>'})
    with pytest.raises(SkillError):
        await render_svg(ctx, {"svg": "no svg here"})


async def test_render_svg_stores_attachment(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await render_svg(context, {"svg": _OK_SVG, "title": "Схема тест"})
    payload = result.payload
    assert payload is not None
    assert payload["filename"].endswith(".svg")
    conv_id = str(context.conversation.id)
    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert b"<svg" in response.content


async def test_two_chats_do_not_share_file_names(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    ctx1 = await _conversation(app, owner)
    ctx2 = await _conversation(app, owner)
    r1 = await render_svg(ctx1, {"svg": _OK_SVG, "title": "Схема"})
    r2 = await render_svg(ctx2, {"svg": _OK_SVG, "title": "Схема"})
    assert r1.payload is not None and r2.payload is not None
    # Each chat gets its own "Схема.svg" — no cross-chat "(2)" suffix.
    assert r1.payload["filename"] == "Схема.svg"
    assert r2.payload["filename"] == "Схема.svg"


async def test_repeated_generation_replaces_instead_of_duplicating(
    app, owner, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    first = await render_svg(context, {"svg": _OK_SVG, "title": "Схема"})
    second = await render_svg(context, {"svg": _OK_SVG, "title": "Схема"})
    assert first.payload is not None and second.payload is not None
    conv_id = str(context.conversation.id)
    listing = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments", headers=owner["headers"]
    )
    names = [item["name"] for item in listing.json()["items"]]
    # No "(2)"-style duplicates: exactly one generated "Схема.svg" remains.
    assert names.count("Схема.svg") == 1
    assert not any("(2)" in name for name in names)
