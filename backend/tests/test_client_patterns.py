"""Regression tests for patterns seen in real client chats and bug reports.

Synthetic data only: the scenarios mirror client requests (calculations without
tools, official-source research, Excel files/dates, follow-ups "продолжай",
preset switching by Russian name, file references with wrong case) without
copying any customer content.

Run: python -m pytest tests/test_client_patterns.py -q
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from io import BytesIO

import httpx
import pytest
from openpyxl import Workbook, load_workbook

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.user import User
from app.services import url_fetch as url_fetch_service
from app.services.ai.base import ProviderMessage
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.chat import (
    _provider_tool_specs,
    _resolve_skills,
    _tool_specs,
    select_provider_skills,
)
from app.services.file_versions import _BytesStream
from app.services.spreadsheet import SpreadsheetError, apply_ops_bytes
from app.services.url_fetch import fetch_url
from app.services.workspace import create_file
from app.skills.handlers import (
    SkillContext,
    SkillError,
    _find_chat_file,
    read_chat_file,
    set_chat_preset,
)
from app.skills.handlers import (
    fetch_url as fetch_url_skill,
)
from tests.conftest import TEST_SECRET

# --- provider tool scoping + compact descriptions ------------------------------


def _web_settings() -> Settings:
    return Settings(
        environment="test",
        jwt_secret=TEST_SECRET,
        web_search_provider="searxng",
        searxng_url="http://searxng:8080",
        browser_url="http://browser:8100",
    )


def _plain_conversation() -> Conversation:
    return Conversation(
        user_id=uuid.uuid4(),
        title="Chat",
        model="test-model",
        agent_key=None,
        research_mode=False,
    )


CALC_PROMPT = (
    "Посчитай по этим данным продажи за три месяца и выведи таблицу по месяцам; "
    "в конце — 3 коротких вывода. Все числа перепроверь."
)
RESEARCH_PROMPT = (
    "Проверь по официальным источникам (python.org), какая сейчас последняя "
    "стабильная версия Python, и назови 3 изменения. Дай ссылки."
)
XLSX_PROMPT = (
    "Создай настоящий Excel-файл (.xlsx) с листом «Бюджет» и таблицей; в колонке "
    "«Отклонение» должна быть формула =C2-B2. Сохрани файл как budget.xlsx."
)
CODE_PROMPT = "Напиши на Python функцию normalize_phone(value: str) -> str и 5 примеров assert."


def test_plain_calc_turn_sends_a_small_scoped_tool_set() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    all_keys = {skill.key for skill in all_skills}
    assert {"spreadsheet_edit", "web_search", "fetch_url", "ssh_run"} <= all_keys

    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=CALC_PROMPT)],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"list_files", "update_plan", "read_skill_resource"} <= keys
    # Web tools stay available like in OpenCode; spreadsheet, ssh and preset
    # tools stay out for a pure calculation.
    assert {"web_search", "fetch_url"} <= keys
    assert "spreadsheet_edit" not in keys
    assert "browser_read" not in keys
    assert "ssh_run" not in keys
    assert "create_user_preset" not in keys

    full_chars = len(json.dumps([asdict(s) for s in _tool_specs(all_skills)], default=str))
    compact_chars = len(
        json.dumps([asdict(s) for s in _provider_tool_specs(selected)], default=str)
    )
    # Base payload still drops by at least ~65% on a plain chat (was ~17k tokens).
    assert compact_chars < full_chars * 0.35


@pytest.mark.parametrize(
    "prompt",
    [
        "Можешь мне подобрать мировые системы контроля пристегнут ли водитель?",
        "Какие есть системы контроля ремня безопасности водителя?",
        "Расскажи, как работают OEM-системы контроля пристёгнутости.",
    ],
)
def test_informational_prompts_do_not_offer_plan_tool(prompt: str) -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=prompt)],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert "update_plan" not in keys


def test_real_overview_prompt_exposes_basic_web_tools_without_subagents() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [
            ProviderMessage(
                role="user",
                content="Можешь мне подобрать мировые системы контроля пристегнут ли водитель?",
            )
        ],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"web_search", "fetch_url"} <= keys
    assert "research" not in keys
    assert "browser_read" not in keys
    assert "run_subagent" not in keys
    assert "update_plan" not in keys


def test_english_factual_question_always_gets_web_tools() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [
            ProviderMessage(
                role="user",
                content=(
                    "What painting was stolen from The Louvre exactly 56 years "
                    "before the birth of activist and songwriter Serj Tankian?"
                ),
            )
        ],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"web_search", "fetch_url"} <= keys
    assert "research" not in keys
    assert "browser_read" not in keys


def test_research_mode_still_offers_plan_and_deep_web_tools() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    conversation.research_mode = True
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content="обзор рынка")],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert "update_plan" in keys
    assert {"research", "browser_read", "web_search", "fetch_url"} <= keys


def test_research_turn_exposes_direct_fetch_and_web_tools() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=RESEARCH_PROMPT)],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"fetch_url", "web_search"} <= keys
    assert "research" not in keys
    assert "browser_read" not in keys
    assert "run_subagent" not in keys
    assert "spreadsheet_edit" not in keys
    # fetch_url must be in the resolved catalog for every normal chat when web is on.
    assert "fetch_url" in {skill.key for skill in all_skills}


@pytest.mark.parametrize(
    "prompt",
    [
        "Какой SoM-модуль подойдёт для промышленного планшета? Рассматриваю Forlinx и Ebyte.",
        "Какой ИИ-агент хорошо справится с проектированием несложных печатных плат?",
        "Имеет ли смысл менять наш OCCT на Solidcore?",
        "Какой максимальный налоговый вычет при покупке квартиры?",
    ],
)
def test_external_research_prompts_expose_web_tools(prompt: str) -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=prompt)],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"fetch_url", "web_search"} <= keys
    assert "research" not in keys
    assert "browser_read" not in keys
    assert "run_subagent" not in keys


def test_xlsx_turn_exposes_spreadsheet_tools_without_ssh() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=XLSX_PROMPT)],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert {"spreadsheet_edit", "spreadsheet_read", "doc_generate", "list_files"} <= keys
    assert {"web_search", "fetch_url"} <= keys
    assert "ssh_run" not in keys


def test_code_turn_exposes_coding_tools_without_office() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [ProviderMessage(role="user", content=CODE_PROMPT)],
        settings,
    )
    keys = {skill.key for skill in selected}
    # Plain chat has no role-specific run_python, but the code turn enables the
    # file/script group; office tools stay out, web tools remain like OpenCode.
    assert {"list_files", "read_lines", "read_chat_file", "search_files"} <= keys
    assert "spreadsheet_edit" not in keys
    assert {"web_search", "fetch_url"} <= keys
    assert "ssh_run" not in keys


def test_followup_continue_keeps_tools_from_recent_user_turns() -> None:
    settings = _web_settings()
    conversation = _plain_conversation()
    all_skills = _resolve_skills(conversation, settings)
    selected = select_provider_skills(
        all_skills,
        conversation,
        [
            ProviderMessage(role="user", content=XLSX_PROMPT),
            ProviderMessage(role="assistant", content="Готово."),
            ProviderMessage(role="user", content="продолжай"),
        ],
        settings,
    )
    keys = {skill.key for skill in selected}
    assert "spreadsheet_edit" in keys


def test_compact_tool_description_shortens_but_keeps_first_sentence() -> None:
    settings = _web_settings()
    all_skills = _resolve_skills(_plain_conversation(), settings)
    full = {skill.key: skill for skill in all_skills}
    compact = {spec.name: spec for spec in _provider_tool_specs(all_skills)}
    spec = compact["spreadsheet_edit"]
    assert len(spec.description) <= 241
    assert spec.description.endswith("…") or len(spec.description) <= 240
    assert spec.description != full["spreadsheet_edit"].description
    # Critical schema fields are preserved.
    assert "properties" in spec.parameters
    assert spec.parameters.get("required")


# --- preset aliases observed in client chats ----------------------------------


async def _context(app, owner, *, agent_key: str | None = None) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(
            user_id=user.id, title="Chat", model="test-model", agent_key=agent_key
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


async def test_set_chat_preset_accepts_client_names_and_aliases(app, owner) -> None:
    context = await _context(app, owner)
    for raw in (
        "исследование и обучение",
        "Исследование и обучение",
        "research",
        "learning",
        "research_and_learning",
        "research_learning",
    ):
        result = await set_chat_preset(context, {"preset_key": raw})
        assert result.payload["preset_key"] == "research_learning"
    with pytest.raises(SkillError, match="unknown preset") as caught:
        await set_chat_preset(context, {"preset_key": "no_such_preset"})
    # Helpful error lists real keys (the old error was just "unknown preset key").
    assert "research_learning" in str(caught.value)


# --- spreadsheet patterns (Excel budget + dates from client chats) -------------


def test_new_spreadsheet_accepts_guessed_sheet_name_and_renames_in_one_call() -> None:
    ops = [
        {"op": "set_cell", "sheet": "Sheet", "cell": "A1", "value": "Статья"},
        {"op": "set_cell", "sheet": "Sheet", "cell": "B1", "value": "План"},
        {"op": "set_cell", "sheet": "Sheet", "cell": "A2", "value": "Аренда"},
        {"op": "set_cell", "sheet": "Sheet", "cell": "B2", "value": 120000},
        {"op": "set_formula", "sheet": "Sheet", "cell": "C2", "formula": "=B2*2"},
        {"op": "rename_sheet", "sheet": "Sheet", "name": "Бюджет"},
    ]
    output, summary = apply_ops_bytes(None, None, ops)
    workbook = load_workbook(BytesIO(output), data_only=False)
    assert workbook.sheetnames == ["Бюджет"]
    sheet = workbook["Бюджет"]
    assert sheet["A1"].value == "Статья"
    assert sheet["B2"].value == 120000
    assert sheet["C2"].value == "=B2*2"
    assert summary["sheets"][0]["name"] == "Бюджет"


def test_multi_sheet_workbook_still_requires_exact_sheet_name() -> None:
    workbook = Workbook()
    workbook.active.title = "Первый"
    workbook.create_sheet("Второй")
    buffer = BytesIO()
    workbook.save(buffer)
    with pytest.raises(SpreadsheetError, match="лист не найден"):
        apply_ops_bytes(
            buffer.getvalue(),
            "book.xlsx",
            [{"op": "set_cell", "sheet": "Sheet", "cell": "A1", "value": "x"}],
        )


def test_date_column_format_edit_pattern() -> None:
    # Client report BR-0010: dates arrived in an odd format; fix the column to
    # DD.MM.YYYY with a style operation without rebuilding the workbook.
    ops = [
        {"op": "set_cell", "cell": "A1", "value": "Дата"},
        {"op": "set_cell", "cell": "A2", "value": 46037},
        {"op": "set_style", "cell": "A2", "number_format": "DD.MM.YYYY"},
    ]
    output, _summary = apply_ops_bytes(None, None, ops)
    sheet = load_workbook(BytesIO(output), data_only=False)["Лист1"]
    assert sheet["A2"].number_format == "DD.MM.YYYY"
    assert sheet["A2"].value is not None


# --- file lookup variants ("файл не найден" in client chats) -------------------


async def _chat_file(context: SkillContext, name: str, subfolder: str | None = None):
    hidden = await get_or_create_attachments_project(
        context.session, context.settings, context.user
    )
    folder = f"chat-{context.conversation.id}"
    if subfolder:
        folder = f"{folder}/{subfolder}"
    row = await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(b"data"),
        name,
        "text/plain",
        folder,
    )
    row.anonymized_text = "строка 1\nстрока 2"
    await attach_file(context.session, context.user, context.conversation, row.id, context.settings)
    await context.session.commit()
    return row


async def test_chat_file_lookup_tolerates_case_slashes_and_suggests_missing(app, owner) -> None:
    context = await _context(app, owner)
    await _chat_file(context, "Расходы 2026.xlsx", subfolder="Отчёты")
    await _chat_file(context, "Заметка.txt")

    _project, row = await _find_chat_file(context, "расходы 2026.xlsx")
    assert row is not None and row.name == "Расходы 2026.xlsx"
    _project, row = await _find_chat_file(context, "отчёты\\расходы 2026.xlsx")
    assert row is not None and row.name == "Расходы 2026.xlsx"
    _project, row = await _find_chat_file(context, f"chat-{context.conversation.id}/Заметка.txt")
    assert row is not None and row.name == "Заметка.txt"

    # Reading via a close variant works; a truly missing file lists real names.
    result = await read_chat_file(context, {"name": "заметка.txt"})
    assert result.payload is not None
    assert result.payload["name"] == "Заметка.txt"
    assert "строка 1" in result.payload["content"]
    with pytest.raises(SkillError, match="файл не найден") as caught:
        await read_chat_file(context, {"name": "нет-такого.xlsx"})
    message = str(caught.value)
    assert "Заметка.txt" in message
    assert "Расходы 2026.xlsx" in message


# --- fetch_url network errors are explicit --------------------------------------


async def test_fetch_url_network_error_returns_clear_validation_error() -> None:
    def _boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(Exception) as caught:
        await fetch_url("https://8.8.8.8/", transport=httpx.MockTransport(_boom))
    message = str(caught.value)
    assert "не удалось загрузить страницу" in message
    assert "не удалось выполнить инструмент" not in message


async def test_fetch_url_batch_fetches_multiple_urls_in_one_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_fetch(url: str, *, max_chars: int = 6000, offset: int = 0, **kwargs):
        if url.endswith("/broken"):
            raise Exception("boom")
        return {
            "url": url,
            "title": f"Title {url.rsplit('/', 1)[-1]}",
            "content_type": "text/html",
            "text": f"body for {url}",
            "offset": offset,
            "truncated": False,
            "next_offset": None,
        }

    monkeypatch.setattr(url_fetch_service, "fetch_url", fake_fetch)
    context = SkillContext(session=None, user=None, conversation=None)
    result = await fetch_url_skill(
        context,
        {
            "urls": ["https://example.org/a", "https://example.org/b"],
            "max_chars": 1200,
            "offset": 0,
        },
    )
    assert result.summary == "Загружено страниц: 2/2"
    assert result.payload is not None
    items = result.payload["results"]
    assert [item["title"] for item in items] == ["Title a", "Title b"]
    assert all(item["error"] is None for item in items)

    # One failed page keeps the successful ones and marks only its error.
    partial = await fetch_url_skill(
        context,
        {"urls": ["https://example.org/a", "https://example.org/broken"]},
    )
    assert partial.summary == "Загружено страниц: 1/2"
    assert partial.payload is not None
    assert partial.payload["results"][1]["error"]
    with pytest.raises(SkillError, match="не более 5|urls"):
        await fetch_url_skill(context, {"urls": ["https://e.org/"] * 6})
    with pytest.raises(SkillError, match="либо url, либо urls"):
        await fetch_url_skill(context, {"url": "https://e.org/", "urls": ["https://e.org/"]})
