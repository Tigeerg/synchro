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
    _build_webapp_html,
    _wg_escape,
    _webapp_filename,
    get_handler,
    webapp_generate,
)
from app.skills.registry import load_skills

# Validation failures happen before any DB access, so a bare context is enough.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)

_BASIC_SECTIONS = [
    {"heading": "Постановка", "content": "Описание задачи\n- требование одно\n- требование два"},
    {"heading": "Результат", "content": "Что получим на выходе"},
]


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
    scratch = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(scratch)
    return str(scratch)


# --- pure builders -------------------------------------------------------------


async def test_build_webapp_html_returns_valid_utf8_page() -> None:
    data = _build_webapp_html("Интерфейс", "Описание", _BASIC_SECTIONS)
    text = data.decode("utf-8")
    assert "<!DOCTYPE html>" in text
    assert "<title>Интерфейс</title>" in text
    assert "<h1>Интерфейс</h1>" in text
    assert '<section class="card">' in text
    assert "Постановка" in text
    assert "<li>требование одно</li>" in text


async def test_build_webapp_html_escapes_user_content() -> None:
    data = _build_webapp_html(
        "Док <b>тест</b>",
        "описание & такое",
        [{"heading": "Глава", "content": "текст с <тег> и 'кавычкой'"}],
    )
    text = data.decode("utf-8")
    assert "<b>тест</b>" not in text  # raw tag must not survive into markup
    assert "Док &lt;b&gt;тест&lt;/b&gt;" in text
    assert "текст с &lt;тег&gt;" in text


async def test_wg_escape_handles_all_special_chars() -> None:
    assert _wg_escape('<a "x" & y>') == "&lt;a &quot;x&quot; &amp; y&gt;"


async def test_webapp_filename_strips_paths_and_forces_extension() -> None:
    assert _webapp_filename("t", "../../evil/name.html") == "name.html"
    assert "/" not in _webapp_filename("t", "a/b\\c.html")
    assert "\\" not in _webapp_filename("t", "a/b\\c.html")
    # Wrong extension is replaced by .html.
    assert _webapp_filename("t", "report.txt") == "report.html"
    assert _webapp_filename("Док", None) == "Док.html"


# --- validation ----------------------------------------------------------------


async def test_webapp_generate_requires_title() -> None:
    with pytest.raises(SkillError, match="title"):
        await webapp_generate(_CONTEXT, {"sections": _BASIC_SECTIONS})
    with pytest.raises(SkillError, match="title"):
        await webapp_generate(_CONTEXT, {"title": "  ", "sections": _BASIC_SECTIONS})


async def test_webapp_generate_requires_non_empty_sections() -> None:
    with pytest.raises(SkillError, match="sections"):
        await webapp_generate(_CONTEXT, {"title": "Страница"})
    with pytest.raises(SkillError, match="sections"):
        await webapp_generate(_CONTEXT, {"title": "Страница", "sections": []})


async def test_webapp_generate_rejects_too_many_sections() -> None:
    sections = [{"heading": f"Секция {i}", "content": "текст"} for i in range(21)]
    with pytest.raises(SkillError, match="at most 20"):
        await webapp_generate(_CONTEXT, {"title": "Страница", "sections": sections})


async def test_webapp_generate_rejects_non_object_section() -> None:
    with pytest.raises(SkillError, match=r"sections\[0\]"):
        await webapp_generate(_CONTEXT, {"title": "Страница", "sections": ["x"]})


async def test_webapp_generate_rejects_overlong_heading() -> None:
    with pytest.raises(SkillError, match="heading"):
        await webapp_generate(
            _CONTEXT, {"title": "Страница", "sections": [{"heading": "т" * 201, "content": "т"}]}
        )


async def test_webapp_generate_rejects_overlong_title() -> None:
    with pytest.raises(SkillError, match="title"):
        await webapp_generate(
            _CONTEXT, {"title": "т" * 121, "sections": [{"heading": "h", "content": "c"}]}
        )


# --- registration ---------------------------------------------------------------


def test_webapp_generate_is_registered_everywhere() -> None:
    assert "webapp_generate" in HANDLERS
    assert get_handler("webapp_generate") is webapp_generate
    assert any(skill.key == "webapp_generate" for skill in load_skills())


async def test_webapp_generate_is_exposed_in_chat_tool_specs(app, owner: dict) -> None:
    context = await _conversation(app, owner)
    skills = _resolve_skills(context.conversation)
    assert any(skill.key == "webapp_generate" for skill in skills)
    specs = _tool_specs(skills)
    assert any(spec.name == "webapp_generate" for spec in specs)


def test_webapp_generate_assigned_to_layout_designer() -> None:
    from app.skills.registry import skills_for_agent

    assert any(skill.key == "webapp_generate" for skill in skills_for_agent("layout_designer"))


# --- end-to-end: attachment created and downloaded ------------------------------


async def test_webapp_generate_creates_downloadable_html(app, owner: dict, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await webapp_generate(
        context,
        {"title": "Прототип", "description": "Быстрый макет", "sections": _BASIC_SECTIONS},
    )
    payload = result.payload
    assert payload is not None
    assert payload["sections"] == 2
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert b"<!DOCTYPE html>" in response.content