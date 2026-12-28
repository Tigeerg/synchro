"""RAG step 5.2: lexical document chunk search and search_documents skill."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from app.models.chat import Conversation
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import _resolve_skills
from app.services.doc_chunks import reindex_file_chunks
from app.services.doc_search import (
    extract_terms,
    query_terms,
    search_chunks,
    stem_term,
)
from app.services.embeddings import EmbeddingError
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, delete_file
from app.services.workspace_extract import auto_extract
from app.skills.handlers import SkillContext, SkillError, edit_file
from app.skills.handlers import search_documents as search_documents_skill
from app.skills.registry import get_skill
from tests.conftest import register_second_user
from tests.test_projects import create_project


def test_extract_terms_unicode_case_and_dedup() -> None:
    assert extract_terms("Штрафы, ДОГОВОР 2024 и штрафы!") == [
        "штрафы",
        "договор",
        "2024",
        "и",
    ]
    assert extract_terms("Штраф, Договор, штраф!") == ["штраф", "договор"]
    assert extract_terms("!!! ???") == []
    assert extract_terms("   ") == []
    assert extract_terms("") == []
    assert extract_terms(None) == []  # type: ignore[arg-type]


def test_russian_stemming_and_query_stopwords() -> None:
    assert stem_term("договора") == "договор"
    assert stem_term("договору") == "договор"
    assert stem_term("договор") == "договор"
    assert stem_term("поставки") == "поставк"
    assert stem_term("поставка") == "поставк"
    assert stem_term("Docker123") == "docker123"
    assert query_terms("Что сказано про договор и штраф?") == ["договор", "штраф"]
    assert query_terms("и что про") == ["и", "что", "про"]


async def _create_file(
    app,
    client,
    owner: dict,
    name: str = "doc.txt",
    *,
    content: bytes | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    project = await create_project(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        assert user is not None and project_row is not None
        row = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(content if content is not None else b"data"),
            name,
            "text/plain",
            None,
        )
        row.extracted_text = None
        row.anonymized_text = None
        row.extract_status = "pending"
        await session.commit()
        return user.id, project_row.id, row.id


async def _add_chunks(
    app,
    user_id: uuid.UUID,
    file_id: uuid.UUID,
    chunks: list[tuple[str, int, int]],
    *,
    embeddings: list[list[float] | None] | None = None,
    embedding_models: list[str | None] | None = None,
) -> None:
    async with app.state.db.session_factory() as session:
        for chunk_no, (text, start_line, end_line) in enumerate(chunks):
            embedding = None
            if embeddings is not None and chunk_no < len(embeddings):
                embedding = embeddings[chunk_no]
            embedding_model = None
            if embedding_models is not None and chunk_no < len(embedding_models):
                embedding_model = embedding_models[chunk_no]
            session.add(
                DocChunk(
                    user_id=user_id,
                    file_id=file_id,
                    chunk_no=chunk_no,
                    text=text,
                    start_line=start_line,
                    end_line=end_line,
                    embedding=embedding,
                    embedding_model=embedding_model,
                )
            )
        await session.commit()


async def test_search_chunks_cyrillic_ranking_limit_scope_and_foreign(app, client, owner) -> None:
    user_id, _project_id, file_a = await _create_file(app, client, owner, "договор.docx")
    _user_id_b, _project_b, file_b = await _create_file(app, client, owner, "notes.txt")
    await _add_chunks(
        app,
        user_id,
        file_a,
        [
            ("ШТРАФ штраф штраф", 1, 3),
            ("Договор и Штраф", 4, 6),
            ("просто текст", 7, 8),
        ],
    )
    await _add_chunks(app, user_id, file_b, [("Штраф в примечании", 1, 1)])

    # Another user's chunk must never be visible.
    other = await register_second_user(client)
    other_user = uuid.UUID(other["user"]["id"])
    project_other = await create_project(client, other["headers"])
    async with app.state.db.session_factory() as session:
        other_user_row = await session.get(User, other_user)
        other_project = await session.get(Project, uuid.UUID(project_other["id"]))
        assert other_user_row is not None and other_project is not None
        foreign = await create_file(
            session,
            other_user_row,
            other_project,
            app.state.settings,
            _BytesStream(b"data"),
            "secret.txt",
            "text/plain",
            None,
        )
        foreign.extract_status = "none"
        await session.commit()
        foreign_id = foreign.id
    await _add_chunks(app, other_user, foreign_id, [("Штраф секретный", 1, 1)])

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        results = await search_chunks(session, user, "шТрАф")
        assert len(results) == 3
        assert all(item["file_id"] != str(foreign_id) for item in results)
        assert results[0]["text"] == "ШТРАФ штраф штраф"
        assert results[0]["score"] == 3.0
        assert results[0]["start_line"] == 1 and results[0]["end_line"] == 3
        assert results[0]["path"] == "договор.docx"
        assert results[0]["name"] == "договор.docx"
        assert results[0]["chunk_no"] == 0
        assert {item["score"] for item in results[1:]} == {1.0}
        assert {item["text"] for item in results[1:]} == {
            "Договор и Штраф",
            "Штраф в примечании",
        }

        multi = await search_chunks(session, user, "штраф договор")
        assert [item["text"] for item in multi] == [
            "ШТРАФ штраф штраф",
            "Договор и Штраф",
            "Штраф в примечании",
        ]
        assert [item["score"] for item in multi] == [3.0, 2.0, 1.0]

        limited = await search_chunks(session, user, "штраф", limit=1)
        assert len(limited) == 1 and limited[0]["text"] == "ШТРАФ штраф штраф"
        clamped = await search_chunks(session, user, "штраф", limit=99)
        assert len(clamped) == 3

        only_b = await search_chunks(session, user, "штраф", file_ids=[file_b])
        assert [item["file_id"] for item in only_b] == [str(file_b)]
        assert await search_chunks(session, user, "штраф", file_ids=[]) == []
        assert await search_chunks(session, user, "!!! ???") == []
        assert await search_chunks(session, user, "   ") == []


async def test_search_chunks_matches_russian_word_forms(app, client, owner) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "договор.docx")
    await _add_chunks(
        app,
        user_id,
        file_id,
        [
            ("Сроки поставки и оплата по договору.", 1, 1),
            ("Штраф за просрочку оплаты.", 2, 2),
            ("Прочий текст без условий.", 3, 3),
        ],
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        by_case = await search_chunks(session, user, "договора")
        assert [item["text"] for item in by_case] == ["Сроки поставки и оплата по договору."]
        assert by_case[0]["score"] > 0
        by_stem = await search_chunks(session, user, "поставка")
        assert [item["text"] for item in by_stem] == ["Сроки поставки и оплата по договору."]
        by_payment = await search_chunks(session, user, "оплаты")
        assert {item["text"] for item in by_payment} == {
            "Сроки поставки и оплата по договору.",
            "Штраф за просрочку оплаты.",
        }
        assert by_payment[0]["text"] == "Штраф за просрочку оплаты."
        by_question = await search_chunks(session, user, "Что сказано про договор?")
        assert [item["text"] for item in by_question] == ["Сроки поставки и оплата по договору."]


async def test_search_chunks_clips_fragment_and_total_chars(app, client, owner) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "long.txt")
    long_text = "термин " + ("a" * 1400)
    chunks = [(f"{long_text}{i}", 1, 1) for i in range(10)]
    await _add_chunks(app, user_id, file_id, chunks)

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        results = await search_chunks(session, user, "термин", limit=10)
    assert len(results) <= 10 and len(results) >= 1
    assert all(len(item["text"]) <= 800 for item in results)
    assert all(item["text"].endswith("...") for item in results)
    assert sum(len(item["text"]) for item in results) <= 6000


async def _projectless_context(app, owner, conversation_title: str = "Chat"):
    session_factory = app.state.db.session_factory
    session = session_factory()
    context_session = await session.__aenter__()
    try:
        user = await context_session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title=conversation_title, model="test-model")
        context_session.add(conversation)
        await context_session.flush()
        hidden = await get_or_create_attachments_project(context_session, app.state.settings, user)
        context = SkillContext(
            session=context_session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        return context, hidden, session
    except Exception:
        await session.__aexit__(None, None, None)
        raise


async def test_search_documents_skill_scopes_file_filter_and_payload(app, owner) -> None:
    context_a, hidden, session_a = await _projectless_context(app, owner, "A")
    try:
        user = context_a.user
        conv_a = context_a.conversation
        file_a = await create_file(
            context_a.session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"data"),
            "docA.txt",
            "text/plain",
            f"chat-{conv_a.id}",
        )
        file_a.extract_status = "none"
        conv_b = Conversation(user_id=user.id, title="B", model="test-model")
        context_a.session.add(conv_b)
        await context_a.session.flush()
        file_b = await create_file(
            context_a.session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"data"),
            "docB.txt",
            "text/plain",
            f"chat-{conv_b.id}",
        )
        file_b.extract_status = "none"
        await context_a.session.commit()
        await _add_chunks(app, user.id, file_a.id, [("Термин в файле A", 1, 2)])
        await _add_chunks(app, user.id, file_b.id, [("Термин в файле B", 1, 1)])

        result = await search_documents_skill(context_a, {"query": "термин"})
        payload = result.payload
        assert payload is not None
        assert result.summary == "Найдено фрагментов: 1"
        assert payload["query"] == "термин"
        assert payload["terms"] == ["термин"]
        assert payload["scope"] == "current"
        assert payload["total"] == 1
        assert payload["items"] == [
            {
                "path": "docA.txt",
                "name": "docA.txt",
                "start_line": 1,
                "end_line": 2,
                "text": "Термин в файле A",
                "score": 1.0,
            }
        ]

        all_result = await search_documents_skill(context_a, {"query": "термин", "scope": "all"})
        all_names = {item["name"] for item in all_result.payload["items"]}
        assert all_names == {"docA.txt", "docB.txt"}
        assert all_result.payload["total"] == 2

        filtered = await search_documents_skill(
            context_a, {"query": "термин", "scope": "all", "file": "docB"}
        )
        assert [item["name"] for item in filtered.payload["items"]] == ["docB.txt"]

        missing_filter = await search_documents_skill(
            context_a, {"query": "термин", "file": "no-such-file"}
        )
        assert missing_filter.payload["items"] == []
        assert missing_filter.payload["total"] == 0
        assert missing_filter.summary == "Найдено фрагментов: 0"

        punctuation = await search_documents_skill(context_a, {"query": "!!! ???"})
        assert punctuation.payload["terms"] == []
        assert punctuation.payload["items"] == []

        for bad in (
            {"query": "x" * 501},
            {"query": "термин", "file": "x" * 301},
            {"query": "термин", "scope": "other"},
            {"query": "термин", "limit": 0},
            {"query": "термин", "limit": 11},
            {},
        ):
            with pytest.raises(SkillError):
                await search_documents_skill(context_a, bad)
    finally:
        await context_a.session.close()


async def test_search_documents_project_chat_current_scope(app, client, owner) -> None:
    # Project chat sees project files; a file from another project is excluded.
    project = await create_project(client, owner["headers"])
    other_project = await create_project(client, owner["headers"], name="Other")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        other_project_row = await session.get(Project, uuid.UUID(other_project["id"]))
        assert user is not None and project_row is not None and other_project_row is not None
        project_file = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(b"data"),
            "project.txt",
            "text/plain",
            None,
        )
        outside_file = await create_file(
            session,
            user,
            other_project_row,
            app.state.settings,
            _BytesStream(b"data"),
            "outside.txt",
            "text/plain",
            None,
        )
        project_file.extract_status = "none"
        outside_file.extract_status = "none"
        conversation = Conversation(
            user_id=user.id,
            project_id=project_row.id,
            title="Project chat",
            model="test-model",
        )
        session.add(conversation)
        await session.commit()
        project_file_id = project_file.id
        outside_file_id = outside_file.id
        conv_id = conversation.id
        assert conv_id != uuid.UUID(int=0)
    await _add_chunks(app, user.id, project_file_id, [("Термин проекта", 1, 1)])
    await _add_chunks(app, user.id, outside_file_id, [("Термин другого проекта", 1, 1)])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = await session.get(Conversation, conv_id)
        assert user is not None and conversation is not None
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        result = await search_documents_skill(context, {"query": "термин"})
        assert result.payload["items"][0]["path"] == "project.txt"
        assert result.payload["total"] == 1


async def test_search_finds_fresh_edit_and_skips_deleted_file(app, owner) -> None:
    context, hidden, session_handle = await _projectless_context(app, owner, "Edit")
    try:
        user = context.user
        row = await create_file(
            context.session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"hello world\n"),
            "a.txt",
            "text/plain",
            f"chat-{context.conversation.id}",
        )
        row.extracted_text = "hello world\n"
        row.anonymized_text = "hello world\n"
        row.extract_status = "ready"
        await context.session.commit()
        await reindex_file_chunks(app.state.db, user.id, row.id)
        assert await search_chunks(context.session, user, "world")

        await edit_file(context, {"path": "a.txt", "find": "world", "replace": "there"})
        async with app.state.db.session_factory() as session:
            fresh_user = await session.get(User, user.id)
            assert fresh_user is not None
            found_new = await search_chunks(session, fresh_user, "there")
            found_old = await search_chunks(session, fresh_user, "world")
        assert found_new and found_new[0]["text"].strip() == "hello there"
        assert found_old == []

        async with app.state.db.session_factory() as session:
            fresh_user = await session.get(User, user.id)
            hidden_row = await session.get(Project, hidden.id)
            assert fresh_user is not None and hidden_row is not None
            await delete_file(session, fresh_user, app.state.settings, hidden_row.id, row.id)
            after_delete = await search_chunks(session, fresh_user, "there")
        assert after_delete == []
    finally:
        await context.session.close()
        await session_handle.__aexit__(None, None, None)


async def test_search_finds_chunks_created_by_auto_extract(app, client, owner) -> None:
    user_id, project_id, file_id = await _create_file(
        app,
        client,
        owner,
        "note.txt",
        content="Договор про штраф alice@example.com".encode(),
    )
    await auto_extract(app.state.db, app.state.settings, user_id, project_id, file_id)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        results = await search_chunks(session, user, "договор")
    assert results
    assert results[0]["name"] == "note.txt"
    assert "[EMAIL_1]" in results[0]["text"]
    assert "alice@example.com" not in results[0]["text"]
    # A "live" update via direct row change + reindex is also found.
    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, file_id)
        assert file_row is not None
        file_row.anonymized_text = "Свежий текст про пени"
        await session.commit()
    await reindex_file_chunks(app.state.db, user_id, file_id)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        fresh = await search_chunks(session, user, "пени")
        stale = await search_chunks(session, user, "договор")
    assert fresh and fresh[0]["text"] == "Свежий текст про пени"
    assert stale == []


async def test_search_documents_skill_registered_and_always_available() -> None:
    skill = get_skill("search_documents")
    assert skill is not None
    assert skill.danger == "safe"
    assert skill.tier == "base"
    assert skill.trust == "platform"
    assert skill.version == "1.0.0"
    assert skill.review_status == "reviewed"
    properties = skill.input_schema["properties"]
    assert properties["query"]["maxLength"] == 500
    assert properties["file"]["maxLength"] == 300
    assert properties["scope"]["enum"] == ["current", "all"]
    assert properties["limit"]["minimum"] == 1
    assert properties["limit"]["maximum"] == 10
    conversation = Conversation(user_id=uuid.uuid4(), title="Chat", model="test-model")
    keys = {item.key for item in _resolve_skills(conversation)}
    assert "search_documents" in keys


def _hybrid_settings(app, **overrides):
    values: dict = {
        "embeddings_model": "hybrid-model",
        "embeddings_base_url": "https://embed.example.com/v1",
        "embeddings_api_key": "secret-hybrid-key",
        "embeddings_dimensions": 3,
    }
    values.update(overrides)
    return app.state.settings.model_copy(update=values)


def _fake_embed_query(vector=None, *, exc: Exception | None = None):
    calls: list[tuple[str, str]] = []

    async def fake(settings, query: str):
        calls.append((settings.embeddings_model, query))
        if exc is not None:
            raise exc
        return list(vector or [])

    fake.calls = calls  # type: ignore[attr-defined]
    return fake


async def test_search_chunks_hybrid_semantic_and_ranking(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "hybrid.txt")
    model = "hybrid-model"
    await _add_chunks(
        app,
        user_id,
        file_id,
        [
            ("штраф штраф", 1, 1),
            ("просто про кошку", 2, 2),
            ("штраф", 3, 3),
            ("совсем другое", 4, 4),
        ],
        embeddings=[
            [1.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ],
        embedding_models=[model, model, model, model],
    )
    settings = _hybrid_settings(app)
    fake = _fake_embed_query([1.0, 0.0, 0.0])
    monkeypatch.setattr("app.services.doc_search.embed_query", fake)

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        results = await search_chunks(session, user, "штраф", settings=settings)
        again = await search_chunks(session, user, "штраф", settings=settings)

    assert len(fake.calls) == 2
    assert results == again
    assert [item["text"] for item in results] == [
        "штраф штраф",
        "просто про кошку",
        "штраф",
    ]
    scores = [item["score"] for item in results]
    assert scores == pytest.approx([1.0, 0.5, 0.25])
    assert set(results[0]) == {
        "file_id",
        "path",
        "name",
        "start_line",
        "end_line",
        "text",
        "score",
        "chunk_no",
    }
    assert results[0]["name"] == "hybrid.txt"


async def test_search_chunks_hybrid_semantic_finds_no_common_words(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "semantic.txt")
    model = "hybrid-model"
    await _add_chunks(
        app,
        user_id,
        file_id,
        [("кошка мурлычет на окне", 1, 2)],
        embeddings=[[1.0, 0.0, 0.0]],
        embedding_models=[model],
    )
    settings = _hybrid_settings(app)
    fake = _fake_embed_query([1.0, 0.0, 0.0])
    monkeypatch.setattr("app.services.doc_search.embed_query", fake)

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        lexical = await search_chunks(session, user, "кот")
        hybrid = await search_chunks(session, user, "кот", settings=settings)
    assert lexical == []
    assert len(hybrid) == 1
    assert hybrid[0]["text"] == "кошка мурлычет на окне"
    assert hybrid[0]["score"] == pytest.approx(0.5)


async def test_search_chunks_hybrid_respects_file_ids_scope_and_foreign(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_a, file_a = await _create_file(app, client, owner, "a.txt")
    _user_id_b, _project_b, file_b = await _create_file(app, client, owner, "b.txt")
    model = "hybrid-model"
    await _add_chunks(
        app,
        user_id,
        file_a,
        [("кошка мурлычет", 1, 1)],
        embeddings=[[1.0, 0.0, 0.0]],
        embedding_models=[model],
    )
    await _add_chunks(
        app,
        user_id,
        file_b,
        [("собака бежит", 1, 1)],
        embeddings=[[1.0, 0.0, 0.0]],
        embedding_models=[model],
    )
    other = await register_second_user(client)
    other_user = uuid.UUID(other["user"]["id"])
    project_other = await create_project(client, other["headers"], name="ForeignHybrid")
    async with app.state.db.session_factory() as session:
        other_user_row = await session.get(User, other_user)
        other_project = await session.get(Project, uuid.UUID(project_other["id"]))
        assert other_user_row is not None and other_project is not None
        foreign = await create_file(
            session,
            other_user_row,
            other_project,
            app.state.settings,
            _BytesStream(b"data"),
            "secret.txt",
            "text/plain",
            None,
        )
        foreign_id = foreign.id
    await _add_chunks(
        app,
        other_user,
        foreign_id,
        [("кот", 1, 1)],
        embeddings=[[1.0, 0.0, 0.0]],
        embedding_models=[model],
    )
    settings = _hybrid_settings(app)
    fake = _fake_embed_query([1.0, 0.0, 0.0])
    monkeypatch.setattr("app.services.doc_search.embed_query", fake)

    async with app.state.db.session_factory() as session:
        owner_row = await session.get(User, user_id)
        other_row = await session.get(User, other_user)
        assert owner_row is not None and other_row is not None
        only_a = await search_chunks(
            session,
            owner_row,
            "кот",
            file_ids=[file_a],
            settings=settings,
        )
        all_owner = await search_chunks(session, owner_row, "кот", settings=settings)
        foreign_result = await search_chunks(session, other_row, "кот", settings=settings)

    assert [item["file_id"] for item in only_a] == [str(file_a)]
    assert {item["file_id"] for item in all_owner} == {str(file_a), str(file_b)}
    assert all(item["file_id"] != str(foreign_id) for item in all_owner)
    assert [item["file_id"] for item in foreign_result] == [str(foreign_id)]


async def test_search_chunks_hybrid_ignores_other_model_and_broken_vectors(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "broken.txt")
    await _add_chunks(
        app,
        user_id,
        file_id,
        [
            ("кошка", 1, 1),
            ("собака", 2, 2),
            ("птица", 3, 3),
            ("рыба", 4, 4),
        ],
        embeddings=[
            [1.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, 0.0],
            [],
        ],
        embedding_models=["hybrid-model", "other-model", "hybrid-model", "hybrid-model"],
    )
    settings = _hybrid_settings(app)
    monkeypatch.setattr(
        "app.services.doc_search.embed_query",
        _fake_embed_query([1.0, 0.0, 0.0]),
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        results = await search_chunks(session, user, "кот", settings=settings)
    assert [item["text"] for item in results] == ["кошка"]


async def test_search_chunks_hybrid_fallback_on_error_and_disabled(
    app, client, owner, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "fallback.txt")
    await _add_chunks(
        app,
        user_id,
        file_id,
        [("штраф штраф", 1, 1)],
        embeddings=[[1.0, 0.0, 0.0]],
        embedding_models=["hybrid-model"],
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        baseline = await search_chunks(session, user, "штраф")

    error_settings = _hybrid_settings(app)
    failing = _fake_embed_query(
        exc=EmbeddingError("provider failed with secret-hybrid-key and штраф")
    )
    monkeypatch.setattr("app.services.doc_search.embed_query", failing)
    with caplog.at_level("WARNING"):
        async with app.state.db.session_factory() as session:
            user = await session.get(User, user_id)
            assert user is not None
            fallback = await search_chunks(session, user, "штраф", settings=error_settings)
    assert fallback == baseline
    assert "doc_search_embedding_query_failed" in caplog.text
    assert "secret-hybrid-key" not in caplog.text
    assert "штраф" not in caplog.text

    disabled_settings = _hybrid_settings(app, embeddings_model="")
    never_called = _fake_embed_query(vector=[1.0, 0.0, 0.0])
    monkeypatch.setattr("app.services.doc_search.embed_query", never_called)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        disabled = await search_chunks(session, user, "штраф", settings=disabled_settings)
    assert disabled == baseline
    assert never_called.calls == []  # type: ignore[attr-defined]


async def test_search_chunks_hybrid_falls_back_when_only_broken_vectors(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, file_id = await _create_file(app, client, owner, "broken_only.txt")
    await _add_chunks(
        app,
        user_id,
        file_id,
        [("штраф", 1, 1)],
        embeddings=[[1.0, 0.0]],
        embedding_models=["hybrid-model"],
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        baseline = await search_chunks(session, user, "штраф")
    settings = _hybrid_settings(app)
    monkeypatch.setattr(
        "app.services.doc_search.embed_query",
        _fake_embed_query([1.0, 0.0, 0.0]),
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        result = await search_chunks(session, user, "штраф", settings=settings)
    assert result == baseline


async def test_search_documents_skill_passes_settings_for_hybrid(
    app, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    context, hidden, session_a = await _projectless_context(app, owner, "Hybrid")
    try:
        file_row = await create_file(
            context.session,
            context.user,
            hidden,
            app.state.settings,
            _BytesStream(b"data"),
            "semantic.txt",
            "text/plain",
            f"chat-{context.conversation.id}",
        )
        await context.session.commit()
        await _add_chunks(
            app,
            context.user.id,
            file_row.id,
            [("кошка мурлычет", 1, 2)],
            embeddings=[[1.0, 0.0, 0.0]],
            embedding_models=["hybrid-model"],
        )
        settings = _hybrid_settings(app)
        hybrid_context = replace(context, settings=settings)
        monkeypatch.setattr(
            "app.services.doc_search.embed_query",
            _fake_embed_query([1.0, 0.0, 0.0]),
        )
        result = await search_documents_skill(hybrid_context, {"query": "кот"})
        assert result.payload is not None
        assert result.payload["total"] == 1
        assert result.payload["items"] == [
            {
                "path": "semantic.txt",
                "name": "semantic.txt",
                "start_line": 1,
                "end_line": 2,
                "text": "кошка мурлычет",
                "score": 0.5,
            }
        ]
    finally:
        await context.session.close()
        await session_a.__aexit__(None, None, None)


def test_rerank_prefers_phrase_proximity_and_query_coverage() -> None:
    from app.services.doc_search import _rerank_candidates

    items = [
        {
            "file_id": "a",
            "path": "a.txt",
            "name": "a.txt",
            "start_line": 1,
            "end_line": 1,
            "text": "срок оплаты по договору поставки",
            "score": 2.0,
            "chunk_no": 0,
        },
        {
            "file_id": "b",
            "path": "b.txt",
            "name": "b.txt",
            "start_line": 1,
            "end_line": 1,
            "text": "оплаты срок и другие условия",
            "score": 2.0,
            "chunk_no": 0,
        },
        {
            "file_id": "c",
            "path": "c.txt",
            "name": "c.txt",
            "start_line": 1,
            "end_line": 1,
            "text": "нерелевантный текст",
            "score": 0.5,
            "chunk_no": 0,
        },
    ]
    ranked = _rerank_candidates(items, "срок оплаты", ["срок", "оплаты"], 2)
    assert [item["file_id"] for item in ranked] == ["a", "b"]
    assert ranked[0]["score"] == 2.0
