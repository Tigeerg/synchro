from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation, Message, MessageRole
from app.models.project import Project
from app.models.user import User
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import _resolve_skills, _tool_specs
from app.services.workspace import create_file
from app.skills.handlers import HANDLERS, SkillContext, SkillError, get_handler, send_file
from app.skills.registry import load_skills


class _Stream:
    """Async-readable in-memory stream for create_file."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self.offset >= len(self.data):
            return b""
        if size is None or size < 0:
            size = len(self.data)
        chunk = self.data[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


def _scratch_dir(app, tmp_path) -> str:
    scratch = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(scratch)
    return str(scratch)


async def _new_project(session, user: User) -> Project:
    project = Project(
        user_id=user.id,
        name="Project",
        preset_key="personal_assistant",
        default_agent_key="curator",
        agent_keys=["curator"],
    )
    session.add(project)
    await session.flush()
    return project


async def _make_file(session, user: User, project: Project, settings, filename: str):
    return await create_file(
        session, user, project, settings, _Stream(b"hello world"), filename, "text/plain", None
    )


# --- registration -----------------------------------------------------------


def test_send_file_is_registered_everywhere() -> None:
    assert "send_file" in HANDLERS
    assert get_handler("send_file") is send_file
    assert any(skill.key == "send_file" for skill in load_skills())


async def test_send_file_is_exposed_in_chat_tool_specs(app, owner: dict) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        skills = _resolve_skills(conversation)
        assert any(skill.key == "send_file" for skill in skills)
        specs = _tool_specs(skills)
        assert any(spec.name == "send_file" for spec in specs)


# --- attaching a project file ------------------------------------------------


async def test_send_file_attaches_project_file(app, owner: dict, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await _new_project(session, user)
        await _make_file(session, user, project, app.state.settings, "картинка.png")
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Chat", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )

        result = await send_file(context, {"name": "картинка.png"})
        assert result.payload is not None
        assert result.payload["filename"] == "картинка.png"
        attachment_id = uuid.UUID(result.payload["attachment_id"])

        attachment = await session.get(ConversationAttachment, attachment_id)
        assert attachment is not None
        assert attachment.conversation_id == conversation.id
        assert attachment.user_id == user.id

        # Re-sending the same file reuses the same attachment (no duplicate).
        again = await send_file(context, {"name": "картинка.png"})
        assert again.payload is not None
        assert again.payload["attachment_id"] == str(attachment_id)


async def test_send_file_matches_by_path_suffix(app, owner: dict, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await _new_project(session, user)
        await _make_file(session, user, project, app.state.settings, "отчёт.pdf")
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Chat", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )

        result = await send_file(context, {"name": "ОТЧЁТ"})
        assert result.summary == "Файл «отчёт.pdf» прикреплён к чату"
        assert result.payload is not None
        assert result.payload["filename"] == "отчёт.pdf"


# --- project-less chat uses the attachments project --------------------------


async def test_send_file_uses_attachments_project_for_projectless_chat(
    app, owner: dict, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        attachments_project = await get_or_create_attachments_project(
            session, app.state.settings, user
        )
        assert attachments_project.is_system
        await _make_file(session, user, attachments_project, app.state.settings, "заметка.txt")
        conversation = Conversation(user_id=user.id, title="Loose", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        assert conversation.project_id is None
        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )

        result = await send_file(context, {"name": "заметка.txt"})
        assert result.payload is not None
        assert result.payload["filename"] == "заметка.txt"
        attachment = await session.get(
            ConversationAttachment, uuid.UUID(result.payload["attachment_id"])
        )
        assert attachment is not None
        assert attachment.conversation_id == conversation.id


# --- error paths --------------------------------------------------------------


async def test_send_file_not_found(app, owner: dict, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await _new_project(session, user)
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Chat", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )
        with pytest.raises(SkillError, match="файл не найден"):
            await send_file(context, {"name": "нет_такого.txt"})
        # Empty / missing name is rejected too.
        with pytest.raises(SkillError):
            await send_file(context, {})
        with pytest.raises(SkillError):
            await send_file(context, {"name": "   "})


async def test_send_file_ambiguous_lists_candidates(app, owner: dict, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await _new_project(session, user)
        await _make_file(session, user, project, app.state.settings, "puppy.png")
        await _make_file(session, user, project, app.state.settings, "puppy_2.png")
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Chat", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )
        with pytest.raises(SkillError, match="уточните имя"):
            await send_file(context, {"name": "puppy"})


# --- already bound to a message is reused, not duplicated ---------------------


async def test_send_file_reuses_attachment_already_bound_to_message(
    app, owner: dict, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await _new_project(session, user)
        file_row = await _make_file(session, user, project, app.state.settings, "картинка.png")
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Chat", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)

        # Simulate the file already attached and bound to a prior assistant
        # message in this chat.
        message = Message(
            conversation_id=conversation.id,
            sequence=1,
            role=MessageRole.assistant,
            content="prior reply",
        )
        session.add(message)
        await session.flush()
        bound = ConversationAttachment(
            conversation_id=conversation.id,
            file_id=file_row.id,
            user_id=user.id,
            message_id=message.id,
        )
        session.add(bound)
        await session.commit()
        await session.refresh(bound)

        context = SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )
        result = await send_file(context, {"name": "картинка.png"})
        assert result.payload is not None
        assert result.payload["attachment_id"] == str(bound.id)

        count = await session.scalar(
            select(func.count(ConversationAttachment.id)).where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.file_id == file_row.id,
            )
        )
        assert count == 1  # no duplicate row created
