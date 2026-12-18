from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from sqlalchemy import func, select

from app.core.config import Settings
from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.services.ai.base import (
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
)
from app.services.context_compaction import (
    compact_conversation,
    is_context_length_error,
    should_compact,
)

# -- helpers ---------------------------------------------------------------


class CapturingProvider:
    """Provider that records every compaction prompt and returns a controlled result."""

    name = "capturing"

    def __init__(self, text: str = "summary result", finish_reason: str = "stop") -> None:
        self.text = text
        self.finish_reason = finish_reason
        self.prompts: list[str] = []
        self.models: list[str] = []
        self.calls = 0

    async def stream(
        self, messages: list[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]:
        yield ProviderChunk()

    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.calls += 1
        self.models.append(model)
        self.prompts.append(messages[-1].content)
        return ProviderResult(
            text=self.text,
            input_tokens=60,
            output_tokens=30,
            cost_rub=0.01,
            model=model,
            finish_reason=self.finish_reason,
        )


class FailingProvider(CapturingProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.calls += 1
        raise ProviderError("boom")


async def _create_conversation(client, owner) -> uuid.UUID:
    resp = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


async def _add_messages(app, conversation_id: uuid.UUID, count: int, body: str) -> None:
    """Append ``count`` messages continuing the main-thread sequence numbering."""
    async with app.state.db.session_factory() as session:
        last = (
            await session.scalar(
                select(func.max(Message.sequence)).where(
                    Message.conversation_id == conversation_id,
                    Message.branch_id.is_(None),
                )
            )
            or 0
        )
        next_seq = last + 1
        for index in range(count):
            sequence = next_seq + index
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=sequence,
                    role=MessageRole.user if index % 2 == 0 else MessageRole.assistant,
                    content=f"msg{sequence}: {body}",
                )
            )
        await session.commit()


def _settings() -> Settings:
    # Each TEST message is ~100 tokens (body near 400 chars), so with a
    # compact_keep_tokens=100 window only the newest message is kept verbatim and
    # cutoff == max_sequence - 1, which keeps the assertions deterministic.
    return Settings(
        environment="test",
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
        compaction_keep_tokens=100,
        context_buffer_ratio=0.15,
        context_buffer_min_tokens=16_000,
    )


# A body that yields >100 estimated tokens so exactly the newest message fits the
# 100-token keep window. ceil(len/4) must exceed 100 -> len > 400.
_BIG_BODY = "D" * 420  # ceil(420/4)=105 tokens, heavier than the keep window.


# -- should_compact math ---------------------------------------------------


def test_should_compact_below_threshold():
    settings = _settings()  # ratio 0.15, min 16000
    # limit 100000 -> buffer = max(15000, 16000) = 16000 -> threshold 84000.
    assert should_compact(83_999, 100_000, settings) is False
    assert should_compact(84_000, 100_000, settings) is True


def test_should_compact_uses_ratio_when_larger_than_min():
    settings = _settings()
    # limit 300000 -> ratio buffer = 45000 > 16000 -> threshold 255000.
    assert should_compact(254_999, 300_000, settings) is False
    assert should_compact(255_000, 300_000, settings) is True


def test_should_compact_zero_limit():
    settings = _settings()
    assert should_compact(100, 0, settings) is False
    assert should_compact(100, -5, settings) is False


def test_should_compact_window_smaller_than_min_buffer():
    settings = _settings()  # min buffer 16000 is larger than the window
    assert should_compact(0, 100, settings) is False
    assert should_compact(1, 100, settings) is True


# -- is_context_length_error ----------------------------------------------


def test_is_context_length_error_matches_representative_messages():
    for text in (
        "This model's maximum context length is 128000 tokens.",
        "The request exceeds the maximum context window.",
        "Input too long (too many tokens requested).",
        "Your prompt is too long for the context window",
        "max context size 128000 exceeded",
    ):
        assert is_context_length_error(text), text


def test_is_context_length_error_does_not_match_other_errors():
    for text in (
        "rate limit exceeded, try again later",
        "invalid api key",
        "server error 502",
        "",
        "Incorrect API key provided",
    ):
        assert is_context_length_error(text) is False, text


# -- compact_conversation --------------------------------------------------


async def test_compact_builds_summary_and_advances_cutoff(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider(text="## Цель\nпостроить дом")
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, conversation_id)

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert compacted is True
        assert conv is not None
        assert conv.summary == "## Цель\nпостроить дом"
        # Only msg10 is kept verbatim; cutoff = 9.
        assert conv.summary_through_sequence == 9
        assert conv.summary_input_tokens == 60
        assert conv.summary_output_tokens == 30


async def test_compact_is_incremental_over_existing_summary(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    settings = _settings()
    first_provider = CapturingProvider(text="FIRST SUMMARY")
    await compact_conversation(app.state.db, first_provider, settings, conversation_id)

    # Add messages 11..24; the second compaction must carry the existing summary
    # as prior context and only summarise the delta (11..23).
    await _add_messages(app, conversation_id, count=14, body=_BIG_BODY)

    second_provider = CapturingProvider(text="SECOND SUMMARY")
    await compact_conversation(app.state.db, second_provider, settings, conversation_id)

    assert len(second_provider.prompts) == 1
    prompt = second_provider.prompts[0]
    assert "FIRST SUMMARY" in prompt  # prior context is carried forward
    assert "Previous summary" in prompt
    assert "msg10:" in prompt and "msg23:" in prompt  # new older messages included
    assert "msg1:" not in prompt and "msg9:" not in prompt  # no re-summarisation

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert conv is not None
        assert conv.summary == "SECOND SUMMARY"
        assert conv.summary_through_sequence == 23


async def test_compact_noop_when_nothing_older(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    # A few tiny messages all fit the keep window -> nothing older to summarise.
    await _add_messages(app, conversation_id, count=3, body="x")

    provider = CapturingProvider()
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, conversation_id)

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert compacted is False
        assert conv is not None
        assert conv.summary is None
        assert conv.summary_through_sequence == 0
        assert provider.calls == 0


async def test_compact_skips_flow(client, owner, app) -> None:
    flow = await client.get("/api/v1/flow", headers=owner["headers"])
    flow_id = uuid.UUID(flow.json()["id"])
    await _add_messages(app, flow_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider()
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, flow_id)

    assert compacted is False
    assert provider.calls == 0


async def test_compact_does_not_advance_on_truncated_summary(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider(text="partial", finish_reason="length")
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, conversation_id)

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert compacted is False
        assert conv is not None
        assert conv.summary is None
        assert conv.summary_through_sequence == 0
        # The spent tokens are still metered (provider was already paid).
        assert conv.summary_input_tokens == 60


async def test_compact_does_not_advance_on_empty_summary(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider(text="   ")
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, conversation_id)

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert compacted is False
        assert conv is not None
        assert conv.summary is None
        assert conv.summary_through_sequence == 0


async def test_compact_provider_error_no_crash_no_advance(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = FailingProvider()
    settings = _settings()
    compacted = await compact_conversation(app.state.db, provider, settings, conversation_id)

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert compacted is False
        assert conv is not None
        assert conv.summary is None
        assert conv.summary_through_sequence == 0
        # Provider failure is swallowed: nothing spent, nothing advanced.
        assert conv.summary_input_tokens == 0


async def test_compact_meters_into_conversation_and_user_totals(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider()
    settings = _settings()
    await compact_conversation(app.state.db, provider, settings, conversation_id)

    usage = await client.get("/api/v1/usage/summary", headers=owner["headers"])
    assert usage.json()["input_tokens"] == 60
    assert usage.json()["output_tokens"] == 30


async def test_compact_honours_compaction_model_when_resolvable(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)

    provider = CapturingProvider()
    settings = _settings()
    settings.compaction_model = "test-model-2"
    await compact_conversation(app.state.db, provider, settings, conversation_id)

    # The compaction summarizer must use compaction_model, not just fire the call.
    assert provider.calls == 1
    assert provider.models == ["test-model-2"]


# -- HIGH: stale reload after auto-compaction ------------------------------


async def test_auto_compaction_reload_uses_fresh_summary(client, owner, app) -> None:
    """The triggering turn's build_context must see the freshly compacted summary.

    Simulates the stream_message route faithfully: pre-load the conversation in the
    request session, compact in a SEPARATE session (as the route does via
    request.app.state.db), then reload and build_context in the SAME request session.
    A stale reload (no populate_existing) would return the old instance and drop the
    new summary, sending all recent messages instead.
    """
    from app.services.conversations import _reload_conversation
    from app.services.memory import build_context

    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)
    settings = _settings()

    async with app.state.db.session_factory() as request_session:
        # Route pre-loads the conversation into the request session (line ~241).
        conv = await request_session.get(Conversation, conversation_id)
        assert conv is not None
        assert conv.summary is None

        # Triggering compaction runs in a SEPARATE session and commits.
        compacted = await compact_conversation(
            app.state.db, CapturingProvider(text="FRESH SUMMARY"), settings, conversation_id
        )
        assert compacted is True

        # A stale get_owned_conversation-style reload would return the same instance
        # (expire_on_commit=False). The route now uses _reload_conversation instead,
        # which forces a fresh read via populate_existing=True.
        conv = await _reload_conversation(request_session, conversation_id)
        assert conv.summary == "FRESH SUMMARY"
        assert conv.summary_through_sequence == 9

        # The context prepared for THIS turn must include the summary block.
        context = await build_context(request_session, conv, settings)
        summary_block = [m.content for m in context if m.role == "system"]
        assert any("FRESH SUMMARY" in content for content in summary_block)
        recent_msgs = [m.content for m in context if m.role != "system"]
        # Msgs 1..9 have been folded; the now-oldest unfolded message is msg10 only
        # beyond the cutoff, so recent messages are at most the tail kept verbatim.
        assert not any("msg1:" in content for content in recent_msgs)


async def test_auto_compaction_route_uses_fresh_summary_on_triggering_turn(
    client, owner, app, monkeypatch
) -> None:
    """The triggering turn's prepared context MUST contain the fresh summary.

    Wraps the route's prepare_chat to capture the exact context it builds, then
    asserts the summary block is present (older messages folded). With the stale
    get_owned_conversation reload (no populate_existing), prepare_chat would see
    summary=None and send all recent messages on this very turn.
    """
    # Patch the route's imported prepare_chat (bound at import time in the module).
    import app.api.routes.conversations as conv_route
    from app.services.chat import prepare_chat as real_prepare_chat

    captured: list[list] = []

    async def capturing_prepare_chat(session, settings, conversation, payload, **kw):
        result = await real_prepare_chat(session, settings, conversation, payload, **kw)
        captured.append(result.context)
        return result

    monkeypatch.setattr(conv_route, "prepare_chat", capturing_prepare_chat)

    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=30, body=_BIG_BODY)

    saved = (
        app.state.settings.compaction_auto,
        app.state.settings.compaction_keep_tokens,
        app.state.settings.context_buffer_ratio,
        app.state.settings.context_buffer_min_tokens,
        dict(app.state.settings.model_context_windows),
        app.state.settings.default_context_window,
    )
    app.state.settings.compaction_auto = True
    app.state.settings.compaction_keep_tokens = 100
    app.state.settings.context_buffer_ratio = 0.15
    app.state.settings.context_buffer_min_tokens = 0
    app.state.settings.model_context_windows = {"test-model": 200}
    app.state.settings.default_context_window = 200
    try:
        async with app.state.db.session_factory() as session:
            conv = await session.get(Conversation, conversation_id)
            assert conv is not None
            assert conv.summary is None

        async with client.stream(
            "POST",
            f"/api/v1/conversations/{conversation_id}/messages/stream",
            json={"content": "hello there", "model": "test-model"},
            headers=owner["headers"],
        ) as response:
            assert response.status_code == 200
            body = "".join([line.decode() async for line in response.aiter_bytes()])
        assert body.count("event: done") == 1

        # The context prepared for THIS turn must include the fresh summary block.
        assert captured, "prepare_chat was never invoked"
        context = captured[-1]
        summary_block = "".join(m.content for m in context if m.role == "system")
        assert "Краткое резюме диалога" in summary_block or "summary" in summary_block.lower()
        # Older messages have been folded: the recently-kept tail is small.
        recent_msgs = [m.content for m in context if m.role != "system"]
        assert not any("msg1:" in content for content in recent_msgs)

        async with app.state.db.session_factory() as session:
            conv = await session.get(Conversation, conversation_id)
            assert conv is not None
            assert conv.summary is not None
            assert conv.summary_through_sequence == 29
    finally:
        (
            app.state.settings.compaction_auto,
            app.state.settings.compaction_keep_tokens,
            app.state.settings.context_buffer_ratio,
            app.state.settings.context_buffer_min_tokens,
            app.state.settings.model_context_windows,
            app.state.settings.default_context_window,
        ) = saved


async def test_auto_compaction_route_uses_profile_window(client, owner, app, monkeypatch) -> None:
    import app.api.routes.conversations as conv_route
    from app.models.provider_profile import ProviderProfile

    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = uuid.uuid4()
    async with app.state.db.session_factory() as session:
        session.add(
            ProviderProfile(
                id=profile_id,
                user_id=user_id,
                name="Profile small window",
                kind="mock",
                base_url="https://api.example.test/v1",
                models=["profile-model"],
                default_model="profile-model",
                model_context_windows={"profile-model": 200},
                enabled=True,
            )
        )
        await session.commit()

    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert conv is not None
        conv.model = "profile-model"
        conv.provider_profile_id = profile_id
        await session.commit()
    await _add_messages(app, conversation_id, count=20, body=_BIG_BODY)

    monkeypatch.setattr(app.state.settings, "compaction_auto", True)
    monkeypatch.setattr(app.state.settings, "context_buffer_ratio", 0.15)
    monkeypatch.setattr(app.state.settings, "context_buffer_min_tokens", 0)
    # Global window is huge: only the profile's small window should trigger.
    monkeypatch.setattr(app.state.settings, "model_context_windows", {"profile-model": 1_000_000})

    compact_calls: list[uuid.UUID] = []

    async def fake_compact(database, provider, settings, cid, **kwargs):
        compact_calls.append(cid)
        return False

    monkeypatch.setattr(conv_route, "compact_conversation", fake_compact)

    context = await client.get(
        f"/api/v1/conversations/{conversation_id}/context", headers=owner["headers"]
    )
    assert context.status_code == 200, context.text
    assert context.json()["limit_tokens"] == 200

    async def stream_once() -> None:
        async with client.stream(
            "POST",
            f"/api/v1/conversations/{conversation_id}/messages/stream",
            json={"content": "hello there", "model": "profile-model"},
            headers=owner["headers"],
        ) as response:
            assert response.status_code == 200
            async for _line in response.aiter_bytes():
                pass

    await stream_once()
    assert compact_calls == [conversation_id]

    # Raising the profile window stops the route from triggering compaction.
    async with app.state.db.session_factory() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        profile.model_context_windows = {"profile-model": 1_000_000}
        await session.commit()
    await stream_once()
    assert compact_calls == [conversation_id]


async def test_indicator_and_should_compact_share_models_dev_limit(
    client, owner, app, monkeypatch
) -> None:
    from app.services import models_catalog
    from app.services.context_window import estimate_conversation_context
    from app.services.models_catalog import ModelLimits

    async def fake_model_limits(model_id: str):
        if model_id == "catalog-small":
            return ModelLimits(context=500)
        return None

    monkeypatch.setattr(models_catalog, "model_limits", fake_model_limits)
    monkeypatch.setattr(app.state.settings, "model_context_windows", {})
    monkeypatch.setattr(app.state.settings, "context_buffer_min_tokens", 0)
    monkeypatch.setattr(app.state.settings, "context_buffer_ratio", 0.15)

    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert conv is not None
        conv.model = "catalog-small"
        await session.commit()
    await _add_messages(app, conversation_id, count=12, body=_BIG_BODY)

    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/context", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["limit_tokens"] == 500

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert conv is not None
        estimate = await estimate_conversation_context(session, conv, app.state.settings)
    assert estimate.limit_tokens == data["limit_tokens"]
    assert estimate.used_tokens == data["used_tokens"]
    assert should_compact(estimate.used_tokens, estimate.limit_tokens, app.state.settings) is True
    assert should_compact(estimate.used_tokens, 100_000, app.state.settings) is False


# -- too-long recovery -----------------------------------------------------


class StreamOnceProvider:
    """Provider that fails the first stream call as "too long", then succeeds.

    Its ``complete`` returns a real summary so the forced compaction succeeds and
    the request is retried once.
    """

    name = "stream-once"

    def __init__(self) -> None:
        self.stream_calls = 0
        self.complete_calls = 0

    async def stream(
        self, messages: list[ProviderMessage], model: str, tools=()
    ) -> AsyncIterator[ProviderChunk]:
        self.stream_calls += 1
        if self.stream_calls == 1:
            raise ProviderError("input too many tokens, maximum context length exceeded")
        yield ProviderChunk(text="hello", input_tokens=5, output_tokens=2, model=model)
        yield ProviderChunk(input_tokens=5, output_tokens=2, model=model)

    async def complete(self, messages, model, tools=()) -> ProviderResult:
        self.complete_calls += 1
        return ProviderResult(
            text="## Цель\nзавершить разговор",
            input_tokens=40,
            output_tokens=20,
            cost_rub=0.01,
            model=model,
        )


async def test_too_long_recovery_retries_once(client, owner, app) -> None:
    """A provider that fails once with "too long" is compacted and retried once."""
    from app.services.chat import stream_reply

    conversation_id = await _create_conversation(client, owner)
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)
    settings = _settings()

    provider = StreamOnceProvider()
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        prepared = _make_prepared(conv)
        events = [
            event
            async for event in stream_reply(
                session,
                provider,
                conv,
                prepared,
                user=None,
                settings=settings,
                database=app.state.db,
            )
        ]

    assert provider.stream_calls == 2
    assert provider.complete_calls == 1
    deltas = [e.data["text"] for e in events if e.kind == "delta"]
    errors = [e for e in events if e.kind == "error"]
    assert deltas == ["hello"]
    assert not errors

    # The forced compaction advanced the summary cutoff.
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        assert conv is not None
        assert conv.summary_through_sequence == 9


def _make_prepared(conversation) -> object:
    from app.services.chat import PreparedChat

    return PreparedChat(
        conversation_id=str(conversation.id),
        user_message_id="00000000-0000-0000-0000-000000000000",
        model=conversation.model,
        title=conversation.title,
        context=[],
    )


class BranchTooLongProvider(StreamOnceProvider):
    """Always raises a context-length error on the first iteration: never streams."""

    async def stream(
        self, messages: list[ProviderMessage], model: str, tools=()
    ) -> AsyncIterator[ProviderChunk]:
        self.stream_calls += 1
        # Must stay an async generator (contain a yield) so providers.stream() can
        # be iterated with "async for"; the raise happens on the first iteration.
        if self.stream_calls > 0:  # pragma: no cover - always true
            raise ProviderError("request too long: context window exceeded")
        yield ProviderChunk()  # pragma: no cover - never reached


async def test_branch_too_long_does_not_retry_with_main_thread_context(client, owner, app) -> None:
    """A branch turn whose provider errors "too long" must NOT silently retry with
    main-thread context (memory.build_context filters branch_id IS NULL)."""
    from app.models.user import User
    from app.services.branches import create_branch
    from app.services.chat import stream_reply

    conversation_id = await _create_conversation(client, owner)
    # Enough heavy main-thread messages that a forced compaction WOULD succeed (so
    # without the branch guard the recovery would retry with main-thread context).
    await _add_messages(app, conversation_id, count=10, body=_BIG_BODY)
    settings = _settings()

    # Create a real branch rooted at the last main-thread message (create_branch
    # validates the parent belongs to the conversation's main thread).
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = await session.get(Conversation, conversation_id)
        assert user is not None and conv is not None
        parent = await session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.desc())
            .limit(1)
        )
        assert parent is not None
        branch = await create_branch(session, user, conv, parent.id)
        branch_id = branch.id

    provider = BranchTooLongProvider()
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, conversation_id)
        branch = await session.get(ConversationBranch, branch_id)
        assert branch is not None
        prepared = _make_prepared(conv)
        events = [
            event
            async for event in stream_reply(
                session,
                provider,
                conv,
                prepared,
                user=None,
                branch=branch,
                settings=settings,
                database=app.state.db,
            )
        ]

    # For a branch turn, recovery must be skipped: the provider error surfaces
    # cleanly and the provider is NOT re-invoked with main-thread context.
    assert provider.stream_calls == 1
    assert provider.complete_calls == 0
    errors = [e for e in events if e.kind == "error"]
    assert errors
    assert errors[-1].data["code"] == "provider_error"
    # No content was streamed (recovery never ran).
    assert all(e.kind != "delta" for e in events)
