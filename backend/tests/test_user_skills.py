from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.services.ai.base import ToolCall
from app.services.skill_md import SkillImportError, fetch_skill_md, parse_skill_md
from tests.conftest import register_second_user

_FRONTMATTER_MD = """---
name: Sec Audit Skill
description: Runs a read-only audit of expenses.
---
Always cite the source row for every number you report.
"""


def _create_payload(**overrides) -> dict:
    payload: dict = {
        "name": "Audit helper",
        "instruction_body": "ALWAYS audit expenses before answering.",
        "tool_allowlist": ["get_current_time"],
        "role_key": "curator",
    }
    payload.update(overrides)
    return payload


async def _create_skill(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    response = await client.post(
        "/api/v1/user-skills", json=_create_payload(**overrides), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- SKILL.md parser ----------------------------------------------------------


def test_parse_skill_md_extracts_frontmatter() -> None:
    parsed = parse_skill_md(_FRONTMATTER_MD)
    assert parsed["name"] == "Sec Audit Skill"
    assert parsed["description"] == "Runs a read-only audit of expenses."
    body = parsed["instruction_body"]
    assert "Always cite the source row" in body
    assert "---" not in body


def test_parse_skill_md_no_frontmatter_derives_name() -> None:
    parsed = parse_skill_md("# My Tool\n\nDo the thing carefully.")
    assert parsed["name"] == "My Tool"
    assert parsed["instruction_body"] == "# My Tool\n\nDo the thing carefully."


def test_parse_skill_md_empty_body_raises() -> None:
    with pytest.raises(SkillImportError):
        parse_skill_md("")
    with pytest.raises(SkillImportError):
        parse_skill_md("---\nname: X\n---")


# --- fetch_skill_md (SSRF-safe, mocked client) --------------------------------


class _FakeClient:
    def __init__(self, response) -> None:
        self._response = response

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):  # noqa: ANN002
        return False

    async def get(self, url, headers=None):  # noqa: ANN001
        return self._response


def _raw_response(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        text=text,
        request=httpx.Request("GET", "https://raw.githubusercontent.com/u/r/main/SKILL.md"),
    )


async def test_fetch_skill_md_rejects_http_and_bad_host(monkeypatch) -> None:
    monkeypatch.setattr("app.services.skill_md._CLIENT_CLS", _FakeClient(_raw_response("x")))
    with pytest.raises(SkillImportError, match="https"):
        await fetch_skill_md("http://raw.githubusercontent.com/u/r/SKILL.md")
    with pytest.raises(SkillImportError, match="not allowed"):
        await fetch_skill_md("https://example.com/u/r/SKILL.md")


async def test_fetch_skill_md_accepts_raw_github(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.skill_md._CLIENT_CLS", _FakeClient(_raw_response(_FRONTMATTER_MD))
    )
    text = await fetch_skill_md("https://raw.githubusercontent.com/u/r/main/SKILL.md")
    assert "name: Sec Audit Skill" in text


# --- CRUD + ownership ---------------------------------------------------------


async def test_user_skill_crud(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_skill(client, owner["headers"])
    assert created["key"] == "audit_helper"
    assert created["name"] == "Audit helper"
    assert created["role_key"] == "curator"
    assert created["tool_allowlist"] == ["get_current_time"]
    assert created["enabled"] is True

    listed = await client.get("/api/v1/user-skills", headers=owner["headers"])
    assert listed.status_code == 200
    assert any(item["id"] == created["id"] for item in listed.json()["items"])

    loaded = await client.get(f"/api/v1/user-skills/{created['id']}", headers=owner["headers"])
    assert loaded.status_code == 200
    assert loaded.json()["name"] == "Audit helper"

    patched = await client.patch(
        f"/api/v1/user-skills/{created['id']}",
        json={"enabled": False, "tool_allowlist": []},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False
    assert patched.json()["tool_allowlist"] == []

    deleted = await client.delete(f"/api/v1/user-skills/{created['id']}", headers=owner["headers"])
    assert deleted.status_code == 204
    gone = await client.get(f"/api/v1/user-skills/{created['id']}", headers=owner["headers"])
    assert gone.status_code == 404


async def test_user_skill_foreign_owner_404(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_skill(client, owner["headers"])
    other = await register_second_user(client)
    other_headers = other["headers"]
    assert (
        await client.get(f"/api/v1/user-skills/{created['id']}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/user-skills/{created['id']}", json={"enabled": False}, headers=other_headers
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/user-skills/{created['id']}", headers=other_headers)
    ).status_code == 404


async def test_user_skill_limit(client: httpx.AsyncClient, owner: dict, monkeypatch) -> None:
    monkeypatch.setattr("app.services.user_skills.MAX_USER_SKILLS_PER_USER", 1)
    await _create_skill(client, owner["headers"])
    second = await client.post(
        "/api/v1/user-skills", json=_create_payload(name="Another"), headers=owner["headers"]
    )
    assert second.status_code == 409


# --- import -------------------------------------------------------------------


async def test_import_text_derives_key_and_suffix(client: httpx.AsyncClient, owner: dict) -> None:
    first = await client.post(
        "/api/v1/user-skills/import",
        json={"source": "text", "text": _FRONTMATTER_MD},
        headers=owner["headers"],
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["name"] == "Sec Audit Skill"
    assert body["key"] == "sec_audit_skill"

    # Duplicate name derives a "user:<n>" suffix.
    second = await client.post(
        "/api/v1/user-skills/import",
        json={"source": "text", "text": _FRONTMATTER_MD},
        headers=owner["headers"],
    )
    assert second.status_code == 201, second.text
    assert second.json()["key"] == "sec_audit_skill_user:1"


# --- allowlist gate (server-side, prompt-independent) -------------------------


class _ScriptedProvider:
    """Yields one requested tool call, then a plain text answer."""

    name = "skill-scripted"

    def __init__(self, call: ToolCall) -> None:
        self._call = call

    async def stream(self, messages, model, tools=()):  # noqa: ANN001
        from app.services.ai.base import ProviderChunk

        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self._call,), model=model)
        else:
            yield ProviderChunk(text="Готово.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        raise AssertionError("complete is not used in the tool loop")


class _CaptureProvider:
    """Returns plain text and records the messages the model was sent."""

    name = "skill-capture"

    def __init__(self, text: str) -> None:
        self._text = text
        self.seen: list = []

    async def stream(self, messages, model, tools=()):  # noqa: ANN001
        from app.services.ai.base import ProviderChunk

        self.seen = list(messages)
        yield ProviderChunk(text=self._text, model=model)
        yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        raise AssertionError("complete is not used in the tool loop")


def _json_arguments(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments)


def _stream(client: httpx.AsyncClient, headers: dict, conv_id: str, content: str):
    return client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )


async def _new_chat(
    client: httpx.AsyncClient,
    headers: dict,
    agent_key: str | None = None,
    preset_key: str | None = None,
) -> dict:
    payload: dict[str, Any] = {"model": "test-model"}
    if agent_key is not None:
        payload["agent_key"] = agent_key
        payload["preset_key"] = preset_key or "personal_assistant"
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _enable_web_search(app) -> None:
    app.state.settings.web_search_enabled = True
    app.state.settings.web_search_provider = "searxng"
    app.state.settings.searxng_url = "http://localhost:8888"


async def test_allowlist_blocks_unlisted_tool(app, owner, client) -> None:
    _enable_web_search(app)
    await _create_skill(client, owner["headers"])  # allowlist=["get_current_time"], role=curator
    app.state.provider = _ScriptedProvider(
        ToolCall(id="call-ws", name="web_search", arguments=_json_arguments({"query": "x"}))
    )
    conversation = await _new_chat(client, owner["headers"], agent_key="curator")

    response = await _stream(client, owner["headers"], conversation["id"], "search the web")
    assert response.status_code == 200, response.text
    assert "не входит в разрешённый список" in response.text

    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    assert runs.status_code == 200
    items = runs.json()["items"]
    blocked = [item for item in items if item["skill_key"] == "web_search"]
    assert blocked and blocked[0]["status"] == "error"


async def test_allowlist_allows_whitelisted_tool(app, owner, client) -> None:
    await _create_skill(client, owner["headers"])  # allowlist=["get_current_time"], role=curator
    app.state.provider = _ScriptedProvider(
        ToolCall(id="call-now", name="get_current_time", arguments=_json_arguments({}))
    )
    conversation = await _new_chat(client, owner["headers"], agent_key="curator")

    response = await _stream(client, owner["headers"], conversation["id"], "what time is it")
    assert response.status_code == 200, response.text

    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    runs_ok = runs.json()["items"]
    allowed = [item for item in runs_ok if item["skill_key"] == "get_current_time"]
    assert allowed and allowed[0]["status"] == "ok"


# --- overlay injection into the system prompt ---------------------------------


async def test_skill_overlay_injected_and_disabled_removes_it(app, owner, client) -> None:
    skill = await _create_skill(
        client,
        owner["headers"],
        role_key="curator",
        tool_allowlist=[],
        instruction_body="OVERLAY_BODY_MARKER always use footnotes.",
    )
    conversation = await _new_chat(client, owner["headers"], agent_key="curator")

    provider = _CaptureProvider(text="Принято.")
    app.state.provider = provider
    response = await _stream(client, owner["headers"], conversation["id"], "hello")
    assert response.status_code == 200, response.text
    joined = "\n".join(m.content for m in provider.seen if getattr(m, "role", None) == "system")
    assert "OVERLAY_BODY_MARKER" in joined
    assert "[Пользовательский скилл: Audit helper]" in joined

    # Disabling the skill removes the overlay on the next stream.
    await client.patch(
        f"/api/v1/user-skills/{skill['id']}", json={"enabled": False}, headers=owner["headers"]
    )
    provider2 = _CaptureProvider(text="Принято.")
    app.state.provider = provider2
    response2 = await _stream(client, owner["headers"], conversation["id"], "hello again")
    assert response2.status_code == 200, response2.text
    joined2 = "\n".join(m.content for m in provider2.seen if getattr(m, "role", None) == "system")
    assert "OVERLAY_BODY_MARKER" not in joined2


# --- progressive-disclosure resources -----------------------------------------


async def test_user_skill_resources_are_stored_and_validated(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await _create_skill(
        client,
        owner["headers"],
        resources={
            "references/guide.md": "RESOURCE_MARKER",
            "scripts/run.py": "print(1)",
        },
    )
    assert created["resources"] == {
        "references/guide.md": "RESOURCE_MARKER",
        "scripts/run.py": "print(1)",
    }
    bad_prefix = await client.post(
        "/api/v1/user-skills",
        json=_create_payload(resources={"other/x.txt": "x"}),
        headers=owner["headers"],
    )
    assert bad_prefix.status_code == 422
    bad_path = await client.post(
        "/api/v1/user-skills",
        json=_create_payload(resources={"references/../secret.txt": "x"}),
        headers=owner["headers"],
    )
    assert bad_path.status_code == 422


async def test_read_skill_resource_tool_returns_on_demand(app, owner, client) -> None:
    await _create_skill(
        client,
        owner["headers"],
        role_key="curator",
        tool_allowlist=[],
        resources={"references/guide.md": "RESOURCE_MARKER_BODY"},
    )
    conversation = await _new_chat(client, owner["headers"], agent_key="curator")
    app.state.provider = _ScriptedProvider(
        ToolCall(
            id="call-resource",
            name="read_skill_resource",
            arguments=json.dumps({"skill": "audit_helper", "path": "references/guide.md"}),
        )
    )
    response = await _stream(client, owner["headers"], conversation["id"], "read guide")
    assert response.status_code == 200, response.text
    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    items = runs.json()["items"]
    assert any(
        item["skill_key"] == "read_skill_resource"
        and item["status"] == "ok"
        and "RESOURCE_MARKER_BODY" in (item["result"] or "")
        for item in items
    )


# --- skill evaluation (with vs without comparison) ---------------------------


class _EvalProvider:
    name = "eval-test"

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []

    async def stream(self, messages, model, tools=()):  # noqa: ANN001
        raise AssertionError("stream is not used by skill eval")
        yield  # pragma: no cover

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        from app.services.ai.base import ProviderResult

        system = messages[0].content
        prompt = messages[-1].content
        self.seen.append((system, prompt))
        if "Навык:" in system:
            text = "Аудит расходов: суммы сверены по строкам источника."
        else:
            text = "Краткий ответ без проверки."
        return ProviderResult(
            text=text,
            input_tokens=10,
            output_tokens=5,
            cost_rub=0.01,
            model=model,
        )


async def test_skill_eval_compares_with_and_without(app, owner, client) -> None:
    skill = await _create_skill(
        client,
        owner["headers"],
        instruction_body="ALWAYS cite the source row for every number.",
        resources={"references/guide.md": "GUIDE_CONTENT_MARKER"},
    )
    provider = _EvalProvider()
    app.state.provider = provider
    response = await client.post(
        f"/api/v1/user-skills/{skill['id']}/eval",
        json={
            "cases": [
                {
                    "prompt": "Проверь расходы",
                    "expect": ["суммы сверены"],
                    "avoid": ["без проверки"],
                },
                {"prompt": "Дай отчёт", "expect": ["аудит"], "avoid": []},
            ]
        },
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["skill_id"] == skill["id"]
    assert body["used_draft"] is False
    metrics = body["metrics"]
    assert metrics["total"] == 2
    assert metrics["with_passed"] == 2
    assert metrics["without_passed"] == 0
    assert metrics["with_pass_rate"] == 1.0
    assert metrics["without_pass_rate"] == 0.0
    assert metrics["delta"] == 1.0
    assert metrics["with_input_tokens"] == 20
    assert metrics["without_input_tokens"] == 20
    assert metrics["with_output_tokens"] == 10
    assert metrics["cost_rub"] > 0
    first = body["cases"][0]
    assert first["with_skill"]["passed"] is True
    assert first["with_skill"]["matched"] == ["суммы сверены"]
    assert first["without_skill"]["passed"] is False
    assert first["without_skill"]["avoided"] == ["без проверки"]
    # Four completions: two prompts x baseline/skill.
    assert len(provider.seen) == 4
    with_systems = [system for system, _ in provider.seen if "Навык:" in system]
    assert with_systems and "GUIDE_CONTENT_MARKER" in with_systems[0]
    assert all(
        "GUIDE_CONTENT_MARKER" not in system
        for system, _ in provider.seen
        if "Навык:" not in system
    )


async def test_skill_eval_draft_override_and_validation(app, owner, client) -> None:
    skill = await _create_skill(
        client,
        owner["headers"],
        instruction_body="OLD_BODY",
    )
    provider = _EvalProvider()
    app.state.provider = provider
    draft = await client.post(
        f"/api/v1/user-skills/{skill['id']}/eval",
        json={
            "cases": [{"prompt": "Проверь", "expect": ["суммы"], "avoid": []}],
            "instruction_body": "NEW_DRAFT_BODY",
        },
        headers=owner["headers"],
    )
    assert draft.status_code == 200, draft.text
    payload = draft.json()
    assert payload["used_draft"] is True
    with_systems = [system for system, _ in provider.seen if "Навык:" in system]
    assert with_systems and "NEW_DRAFT_BODY" in with_systems[0]
    # The stored skill body was not changed by evaluating a draft.
    loaded = await client.get(f"/api/v1/user-skills/{skill['id']}", headers=owner["headers"])
    assert "instruction_body" not in loaded.json()

    empty_cases = await client.post(
        f"/api/v1/user-skills/{skill['id']}/eval",
        json={"cases": []},
        headers=owner["headers"],
    )
    assert empty_cases.status_code == 422
    blank_prompt = await client.post(
        f"/api/v1/user-skills/{skill['id']}/eval",
        json={"cases": [{"prompt": "   "}]},
        headers=owner["headers"],
    )
    assert blank_prompt.status_code == 422
    other = await register_second_user(client)
    foreign = await client.post(
        f"/api/v1/user-skills/{skill['id']}/eval",
        json={"cases": [{"prompt": "x"}]},
        headers=other["headers"],
    )
    assert foreign.status_code == 404


# --- validation / 422s --------------------------------------------------------


async def test_user_skill_rejects_bad_allowlist_and_targets(
    client: httpx.AsyncClient, owner: dict
) -> None:
    bad_tool = await client.post(
        "/api/v1/user-skills",
        json=_create_payload(tool_allowlist=["ghost_tool"]),
        headers=owner["headers"],
    )
    assert bad_tool.status_code == 422

    bad_role = await client.post(
        "/api/v1/user-skills", json=_create_payload(role_key="ghost_role"), headers=owner["headers"]
    )
    assert bad_role.status_code == 422

    both = await client.post(
        "/api/v1/user-skills",
        json=_create_payload(user_role_key="myrole"),
        headers=owner["headers"],
    )
    assert both.status_code == 422

    empty = await client.post(
        "/api/v1/user-skills",
        json={"name": "X", "instruction_body": "   "},
        headers=owner["headers"],
    )
    assert empty.status_code == 422

    body_overlong = await client.post(
        "/api/v1/user-skills",
        json=_create_payload(instruction_body="x" * 16_001),
        headers=owner["headers"],
    )
    assert body_overlong.status_code == 422


async def test_import_requires_valid_source(app, owner, client) -> None:
    no_text = await client.post(
        "/api/v1/user-skills/import", json={"source": "text"}, headers=owner["headers"]
    )
    assert no_text.status_code == 422
    bad_source = await client.post(
        "/api/v1/user-skills/import",
        json={"source": "ftp", "text": "body"},
        headers=owner["headers"],
    )
    assert bad_source.status_code == 422
