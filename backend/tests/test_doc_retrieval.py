"""RAG step 5.5a: automatic document retrieval context and citation rule."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import prepare_chat
from app.services.doc_chunks import reindex_file_chunks
from app.services.doc_retrieval import (
    DOC_RETRIEVAL_HEADER,
    DOC_RETRIEVAL_RULE,
    build_documents_retrieval_context,
    extract_retrieval_sources,
    verify_retrieval_citations,
)
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from tests.conftest import register_second_user
from tests.test_projects import create_project


async def _create_conversation(
    app,
    owner: dict,
    *,
    project_id: str | None = None,
    title: str = "Documents chat",
) -> tuple[str, uuid.UUID]:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(
            user_id=user.id,
            project_id=uuid.UUID(project_id) if project_id else None,
            title=title,
            model="test-model",
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return str(conversation.id), user.id


async def _create_project_file(
    app,
    client,
    owner: dict,
    project_id: str,
    name: str,
    text: str,
) -> tuple[uuid.UUID, uuid.UUID]:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, uuid.UUID(project_id))
        assert user is not None and project is not None
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(text.encode()),
            name,
            "text/plain",
            None,
        )
        row.extracted_text = text
        row.anonymized_text = text
        row.extract_status = "ready"
        await session.commit()
        user_id, file_id = user.id, row.id
    await reindex_file_chunks(app.state.db, user_id, file_id)
    return user_id, file_id


async def _create_attachment_file(
    app,
    owner: dict,
    conversation_id: str,
    name: str,
    text: str,
) -> tuple[uuid.UUID, uuid.UUID]:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        row = await create_file(
            session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(text.encode()),
            name,
            "text/plain",
            f"chat-{conversation_id}",
        )
        row.extracted_text = text
        row.anonymized_text = text
        row.extract_status = "ready"
        session.add(
            ConversationAttachment(
                conversation_id=uuid.UUID(conversation_id),
                file_id=row.id,
                user_id=user.id,
            )
        )
        await session.commit()
        user_id, file_id = user.id, row.id
    await reindex_file_chunks(app.state.db, user_id, file_id)
    return user_id, file_id


async def _add_chunks(
    app,
    user_id: uuid.UUID,
    file_id: uuid.UUID,
    texts: list[str],
) -> None:
    async with app.state.db.session_factory() as session:
        for index, text in enumerate(texts):
            session.add(
                DocChunk(
                    user_id=user_id,
                    file_id=file_id,
                    chunk_no=index,
                    text=text,
                    start_line=1,
                    end_line=1,
                )
            )
        await session.commit()


async def _prepare_system(
    app,
    conversation_id: str,
    content: str,
    *,
    settings=None,
    branch_id: str | None = None,
) -> list[str]:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        branch = (
            await session.get(ConversationBranch, uuid.UUID(branch_id))
            if branch_id is not None
            else None
        )
        prepared = await prepare_chat(
            session,
            settings or app.state.settings,
            conversation,
            ChatRequest(content=content),
            allowed_models=["test-model"],
            default_model="test-model",
            branch=branch,
        )
        return [message.content for message in prepared.context if message.role == "system"]


def _retrieval_block(system_messages: list[str]) -> str | None:
    for text in system_messages:
        if DOC_RETRIEVAL_HEADER in text:
            start = text.find(DOC_RETRIEVAL_HEADER)
            end = text.find(DOC_RETRIEVAL_RULE)
            if end >= 0:
                return text[start : end + len(DOC_RETRIEVAL_RULE)]
            return text[start:]
    return None


async def test_project_chat_retrieval_block_in_prepare_chat(app, client, owner) -> None:
    project = await create_project(client, owner["headers"], name="RetrievalProject")
    other_project = await create_project(client, owner["headers"], name="OtherProject")
    conversation_id, _user_id = await _create_conversation(app, owner, project_id=project["id"])
    await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "договор.docx",
        "Договор содержит условие о штрафе и сроках оплаты.",
    )
    await _create_project_file(
        app,
        client,
        owner,
        other_project["id"],
        "чужой.docx",
        "Договор и штраф чужого проекта секрет-другого-проекта.",
    )

    system_messages = await _prepare_system(
        app,
        conversation_id,
        "Что сказано про договор и штраф?",
    )
    block = _retrieval_block(system_messages)
    assert block is not None
    assert "--- договор.docx (строки 1–1) ---" in block
    assert "условие о штрафе" in block
    assert "Правило:" in block
    assert "укажи источник" in block
    assert "Не выдумывай цитаты" in block
    assert "чужой.docx" not in block
    assert "секрет-другого-проекта" not in block
    assert block.endswith(DOC_RETRIEVAL_RULE)


async def test_projectless_chat_uses_only_attached_files_of_owner(app, client, owner) -> None:
    conv_a, _user_id = await _create_conversation(app, owner, title="A")
    conv_b, _user_id = await _create_conversation(app, owner, title="B")
    await _create_attachment_file(
        app,
        owner,
        conv_a,
        "документ_А.txt",
        "Уникальный термин чата A.",
    )
    await _create_attachment_file(
        app,
        owner,
        conv_b,
        "документ_Б.txt",
        "Уникальный термин чата B.",
    )

    other = await register_second_user(client)
    conv_foreign, _ = await _create_conversation(app, other, title="Foreign")
    await _create_attachment_file(
        app,
        other,
        conv_foreign,
        "чужой.txt",
        "Уникальный термин чужого пользователя.",
    )

    system_messages = await _prepare_system(app, conv_a, "Что про уникальный термин?")
    block = _retrieval_block(system_messages)
    assert block is not None
    assert "--- документ_А.txt (строки 1–1) ---" in block
    assert f"chat-{conv_a}/" not in block
    assert "документ_Б.txt" not in block
    assert "чужой.txt" not in block
    assert "чужого пользователя" not in block


async def test_retrieval_disabled_short_query_no_files_and_no_match(app, client, owner) -> None:
    project = await create_project(client, owner["headers"], name="NoRetrieval")
    conversation_id, _user_id = await _create_conversation(app, owner, project_id=project["id"])
    await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "note.txt",
        "Текст про договор и штраф.",
    )

    disabled = app.state.settings.model_copy(update={"doc_retrieval_enabled": False})
    disabled_messages = await _prepare_system(
        app,
        conversation_id,
        "расскажи про договор",
        settings=disabled,
    )
    assert _retrieval_block(disabled_messages) is None

    short_messages = await _prepare_system(app, conversation_id, "да")
    assert _retrieval_block(short_messages) is None

    no_match_messages = await _prepare_system(
        app,
        conversation_id,
        "несуществующееслово",
    )
    assert _retrieval_block(no_match_messages) is None

    # A project chat without its own files but with project files still sees the
    # project; a different empty project has no files at all.
    empty_project = await create_project(client, owner["headers"], name="EmptyFilesProject")
    empty_conversation, _ = await _create_conversation(
        app, owner, project_id=empty_project["id"], title="No files"
    )
    no_files_messages = await _prepare_system(
        app,
        empty_conversation,
        "расскажи про договор",
    )
    assert _retrieval_block(no_files_messages) is None


async def test_retrieval_limits_fragments_and_characters(app, client, owner) -> None:
    project = await create_project(client, owner["headers"], name="LimitsProject")
    conversation_id, _user_id = await _create_conversation(app, owner, project_id=project["id"])
    user_id, file_id = await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "long.txt",
        "placeholder",
    )
    async with app.state.db.session_factory() as session:
        # Replace the single reindexed chunk with controlled chunks.
        for row in await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)):
            await session.delete(row)
        await session.commit()
    first = "термин " + "A" * 293
    second = "термин " + "B" * 293
    third = "термин " + "C" * 293
    await _add_chunks(app, user_id, file_id, [first, second, third])
    limits = app.state.settings.model_copy(
        update={"doc_retrieval_max_fragments": 2, "doc_retrieval_max_chars": 500}
    )
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        block = await build_documents_retrieval_context(
            session,
            limits,
            conversation,
            "расскажи про термин",
        )
    assert block is not None
    assert block.count("--- ") == 2
    assert first in block
    assert "A" * 293 in block
    assert "B" * 293 not in block
    # The second fragment is truncated to the remaining budget (500 - 300 = 200).
    assert "B" * 194 not in block
    assert "B" * 193 in block
    assert "C" * 10 not in block


async def test_retrieval_error_logged_and_prepare_chat_survives(
    app, client, owner, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    project = await create_project(client, owner["headers"], name="ErrorProject")
    conversation_id, _user_id = await _create_conversation(app, owner, project_id=project["id"])
    await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "error.txt",
        "Текст про договор и штраф.",
    )

    async def broken_search(*args, **kwargs):
        raise RuntimeError("boom secret-key документ-текст")

    monkeypatch.setattr("app.services.doc_search.search_chunks", broken_search)
    with caplog.at_level("WARNING"):
        system_messages = await _prepare_system(
            app,
            conversation_id,
            "расскажи про договор",
        )
    assert _retrieval_block(system_messages) is None
    assert system_messages
    assert "doc_retrieval_failed" in caplog.text
    assert "secret-key" not in caplog.text
    assert "документ-текст" not in caplog.text


async def test_branch_gets_retrieval_block(app, client, owner) -> None:
    project = await create_project(client, owner["headers"], name="BranchRetrieval")
    conversation_id, user_id = await _create_conversation(
        app, owner, project_id=project["id"], title="Branch chat"
    )
    await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "branch-doc.txt",
        "Договор про штраф для ветки.",
    )
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        parent = Message(
            conversation_id=conversation.id,
            sequence=1,
            role=MessageRole.user,
            content="Исходный вопрос",
        )
        session.add(parent)
        await session.flush()
        branch = ConversationBranch(
            conversation_id=conversation.id,
            parent_message_id=parent.id,
            user_id=user_id,
            title="Ветка",
        )
        session.add(branch)
        await session.commit()
        branch_id = str(branch.id)

    system_messages = await _prepare_system(
        app,
        conversation_id,
        "Что сказано в ветке про договор и штраф?",
        branch_id=branch_id,
    )
    block = _retrieval_block(system_messages)
    assert block is not None
    assert "branch-doc.txt" in block
    assert "Договор про штраф для ветки." in block
    assert DOC_RETRIEVAL_HEADER in block


def test_doc_retrieval_settings_defaults_and_ranges(monkeypatch) -> None:
    from app.core.config import Settings

    monkeypatch.delenv("SYNCHRO_DOC_RETRIEVAL_ENABLED", raising=False)
    monkeypatch.delenv("SYNCHRO_DOC_RETRIEVAL_MAX_FRAGMENTS", raising=False)
    monkeypatch.delenv("SYNCHRO_DOC_RETRIEVAL_MAX_CHARS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.doc_retrieval_enabled is True
    assert settings.doc_retrieval_max_fragments == 4
    assert settings.doc_retrieval_max_chars == 4000
    with pytest.raises(ValueError):
        Settings(doc_retrieval_max_fragments=0)
    with pytest.raises(ValueError):
        Settings(doc_retrieval_max_fragments=11)
    with pytest.raises(ValueError):
        Settings(doc_retrieval_max_chars=499)
    with pytest.raises(ValueError):
        Settings(doc_retrieval_max_chars=20001)


def test_retrieval_citation_verifier_requires_file_and_lines() -> None:
    context = (
        DOC_RETRIEVAL_HEADER
        + "\n--- report.txt (строка 10-14) ---\nКодовое слово: ФЕНИКС-42.\n"
        + DOC_RETRIEVAL_RULE
    )
    assert extract_retrieval_sources(context) == [("report.txt", 10, 14)]
    assert (
        verify_retrieval_citations("Кодовое слово — ФЕНИКС-42 (report.txt, строки 10–14).", context)
        == []
    )
    no_file = verify_retrieval_citations("Кодовое слово — ФЕНИКС-42.", context)
    assert any("нет ссылки на источник" in item for item in no_file)
    no_lines = verify_retrieval_citations("Кодовое слово — ФЕНИКС-42 (report.txt).", context)
    assert any("не указаны строки" in item for item in no_lines)
    assert verify_retrieval_citations("Любой ответ", "без фрагментов") == []
