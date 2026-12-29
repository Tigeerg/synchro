from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.attachment import ConversationAttachment
from app.models.chat import (
    CONVERSATION_MODE_FLOW,
    Conversation,
    ConversationBranch,
    Message,
    MessageRole,
)
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.chat import ChatRequest
from app.services import agent_journal
from app.services.agent_hooks import (
    HookResult,
    HooksConfig,
    execute_hook,
    load_project_hooks,
)
from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ToolCall,
    ToolSpec,
)
from app.services.answer_constraints import check_answer_constraints, constraint_reminder
from app.services.answer_critic import auto_critique_reason, critique_answer
from app.services.branches import build_branch_context
from app.services.context_compaction import (
    compact_conversation,
    is_context_length_error,
    should_compact,
)
from app.services.conversations import validate_model
from app.services.errors import PayloadTooLargeError
from app.services.memory import build_context
from app.services.provider_models import _VISION_ID_HINTS, is_configured_vision_model
from app.services.quotas import check_quota
from app.services.skills_executors import available_executors_for_skill
from app.services.stream_guard import RepetitionGuard
from app.services.tool_approval import ToolApproval, action_arguments
from app.services.tool_runs import record_tool_run
from app.services.usage_accrual import accrue_user_totals
from app.services.workspace_extract import build_extracted_text
from app.skills.handlers import SkillContext, SkillError, SkillResult, get_handler
from app.skills.registry import (
    Skill,
    can_run_on_server,
    filter_skills_by_tier,
    get_skill,
    load_skills,
    skills_for_agent,
)

logger = logging.getLogger(__name__)

EventKind = Literal["meta", "delta", "replace", "done", "error", "tool"]

# Fallback tool-round bounds when no Settings is supplied (Step 2.2.3). The
# effective per-chat limit comes from Settings.max_tool_rounds /
# research_max_tool_rounds; these defaults mirror the config defaults.
DEFAULT_MAX_TOOL_ROUNDS = 200
DEFAULT_RESEARCH_MAX_TOOL_ROUNDS = 250
MAX_TOOL_SUMMARY_CHARS = 200
MAX_TOOL_MESSAGE_CHARS = 100_000
# Large tool results are written to the chat's sandbox workspace and the model
# gets head/tail plus the path (Claude Code-style offload) instead of losing
# data to a hard truncation.
TOOL_OFFLOAD_CHARS = 8_000
TOOL_OFFLOAD_HEAD = 3_000
TOOL_OFFLOAD_TAIL = 1_500
# Long agent loops: keep the newest full tool results and prune older ones once
# the context approaches the model window (OpenCode-style pruning).
TOOL_PRUNE_KEEP_RECENT = 4
TOOL_PRUNE_MAX_CHARS = 1_200
LOOP_COMPACTION_MAX_ATTEMPTS = 2
MAX_RAW_ARGUMENTS_CHARS = 1_000
# Up to three correction rounds after a constraint violation (format/sandbox).
_MAX_ANSWER_CONSTRAINT_RETRIES = 3
# A failing stop hook may send the model back to fix the code twice.
_MAX_STOP_HOOK_RETRIES = 2

# Skills whose result is a saved artifact. After one of them runs we ask the
# model to stop iterating and just summarise — otherwise reasoning models try
# "another, simpler version" and burn the output budget on a redundant pass.
_FILE_PRODUCING_SKILLS = frozenset(
    {
        "create_diagram",
        "create_drawio",
        "create_chart",
        "render_svg",
        "doc_generate",
        "webapp_generate",
        "generate_image",
        "send_file",
    }
)

# Skills that edit and re-attach an existing document/spreadsheet. The model
# occasionally keeps applying tiny one-op batches (14 spreadsheet_edit calls
# in one turn) instead of batching or answering. After one successful edit we
# ask it to finish in at most one more call; after two successes we block.
_EDIT_FILE_SKILLS = frozenset({"spreadsheet_edit", "doc_edit"})
_REPEAT_FILE_SKILL_LIMIT = 2
_FILE_SKILL_ATTEMPT_LIMIT = 4
_REPEAT_LIMITED_FILE_SKILLS = _FILE_PRODUCING_SKILLS | _EDIT_FILE_SKILLS

# Web tools can loop for many rounds chasing 404 datasets; cap them so the
# model uses the collected pages and answers/charts instead of exhausting the
# turn token budget.
_WEB_TOOL_SKILLS = frozenset({"web_search", "research", "fetch_url", "browser_read"})
# OpenCode-style research needs room to verify details (specs, laws, prices)
# instead of stopping after a handful of searches; the overall per-turn tool
# budget still bounds the loop.
_MAX_WEB_TOOL_CALLS_PER_TURN = 40
# Plain chats get the same room as research chats: a hard low cap made answers
# shallow and cut off verification mid-way.
_PLAIN_CHAT_WEB_TOOL_CALLS = 40
# Latency-heavy stateless read-only tools: safe to run concurrently in one round.
_PARALLEL_SAFE_SKILLS = frozenset(
    {
        "fetch_url",
        "web_search",
        "browser_read",
        "research",
        "read_file",
        "read_lines",
        "read_chat_file",
        "list_files",
        "find_files",
        "search_files",
        "search_documents",
        "doc_read",
        "spreadsheet_read",
    }
)
# Tools whose successful result can be reused within the same turn (same args).
_CACHEABLE_READ_SKILLS = frozenset({"fetch_url", "web_search", "browser_read", "research"})
_SVG_SKILLS = frozenset({"create_chart", "render_svg", "create_diagram", "create_drawio"})

# S4 (skills-platform plan, Part J): how long the tool loop waits for an online
# device's ``skill.run`` sandbox to answer a user/community code-skill dispatch.
_DEVICE_SKILL_ROUTE_TIMEOUT_SECONDS = 60

# Step 2.7.2: a block of extracted text of attached project files in the system
# context, capped by Setting.attachment_context_chars.
ATTACHMENT_CONTEXT_HEADER = "Файлы проекта:"
ATTACHMENT_CONTEXT_TRUNC_MARKER = "…обрезано"

# Step 2.7.2: free-form project rules (projects.instructions) injected into a
# project chat's system context, capped by Setting.project_rules_chars.
PROJECT_RULES_CONTEXT_HEADER = "Правила проекта:"

# Step 2.2.3: "Исследователь" research-mode instruction appended to the system
# context of a chat with conversations.research_mode = true. It is our own
# server-side instruction (not a user prompt) so it never leaks base prompts.
RESEARCH_CONTEXT_HEADER = "Режим «Исследователь»:"
RESEARCH_INSTRUCTION = (
    "Ты работаешь в режиме «Исследователь». Чтобы ответить на вопрос «найди и сравни», "
    "проведи многошаговое исследование:\n"
    "1. Разбей вопрос на подвопросы и сформулируй 2–4 разные поисковые формулировки.\n"
    "2. Собери независимые источники: используй скилл research (основной запрос + до 3 "
    "доп. формулировок) и/или несколько web_search с разными запросами.\n"
    "3. Ключевые и первичные источники читай через fetch_url; длинные страницы "
    "дочитывай по частям через offset/next_offset.\n"
    "4. Опирайся только на факты из полученных источников; указывай дату и автора, "
    "если они есть.\n"
    "5. Сравни источники и явно отметь расхождения и то, что источниками не подтверждено.\n"
    "6. Не выдумывай факты и ссылки: ссылки в ответе — только из результатов инструментов.\n"
    "7. Если поиск не настроен или ничего не найдено — прямо скажи об этом.\n"
    "Итоговый отчёт оформи на языке диалога по структуре:\n"
    "— краткий вывод;\n"
    "— разбор по подвопросам (у ключевых утверждений — ссылки на источники);\n"
    "— расхождения и что не подтверждено;\n"
    "— список источников (нумерованные URL)."
)

# Stage 9 (Plan/Act): read-only whitelist enforced while conversations.plan_mode
# is true. Mutating skills are rejected in the shared tool-execution path before
# confirmation/permission checks, so neither streams nor the durable queue can
# bypass the gate. update_plan stays available to write the plan itself.
PLAN_MODE_HEADER = "Режим планирования:"
PLAN_MODE_INSTRUCTION = (
    "Сейчас включён режим «Сначала план». Изучи материалы только чтением "
    "(read-only инструменты), не выполняй изменяющие действия до утверждения плана. "
    "Составь пошаговый план и вызови update_plan; после этого кратко опиши план "
    "пользователю и остановись — дождись утверждения плана."
)
PLAN_MODE_READ_ONLY_SKILLS = frozenset(
    {
        "get_current_time",
        "list_skills",
        "list_presets",
        "list_models",
        "list_projects",
        "list_project_chats",
        "get_chat_settings",
        "list_files",
        "find_files",
        "search_files",
        "read_lines",
        "read_chat_file",
        "search_documents",
        "search_history",
        "search_notes",
        "list_tasks",
        "get_task",
        "list_task_lists",
        "list_events",
        "list_goals",
        "doc_read",
        "spreadsheet_read",
        "web_search",
        "research",
        "fetch_url",
        "browser_read",
        "update_plan",
    }
)
PLAN_MODE_BLOCKED_TEMPLATE = (
    "Режим планирования: действие «{skill}» доступно после утверждения плана. "
    "Составь план через update_plan и дождись утверждения."
)

# Step 2.3.1 (direction B): a short server-side instruction so the assistant knows
# it may customise the user's own presets/skills on request and that every change
# requires confirmation. It mentions only the capability, never base prompts.
PRESET_CUSTOMIZATION_HINT = (
    "Пользовательские пресеты и скилы меняются только по явной просьбе и после "
    "подтверждения в интерфейсе."
)


PROJECT_TOOLS_HINT = (
    "Проекты: для поиска проекта используй list_projects, переноси чат по project_id; "
    "не создавай проект без прямой просьбы. Не утверждай об успехе или содержимом "
    "файлов без результата инструмента."
)

# Stage 10a: short server-side guardrails against formulaic openings, filler,
# repetition and invented facts. Applied to every chat turn, including branches,
# plan/research modes and durable queue turns. Keep this compact and general:
# task-specific rules belong in the user's request or the deterministic validator.
ANSWER_QUALITY_HEADER = "Качество ответа:"
ANSWER_QUALITY_INSTRUCTION = (
    "1. Отвечай сразу по существу, без шаблонных вступлений, пересказа вопроса, "
    "завершающих вопросов вроде «хотите, чтобы я…» и служебных приписок.\n"
    "2. Не выдумывай факты, числа, даты, имена и ссылки: если данных не хватает — "
    "прямо скажи, чего именно. Точные финансовые показатели, капитализацию, цены, "
    "даты, статистику и технические характеристики приводи как факт только при "
    "подтверждении надёжным источником (официальная документация, первоисточник); "
    "рядом с такой цифрой называй источник, а данные вторичных обзоров/блогов "
    "помечай как оценку, а не как официальный факт; при сомнении формулируй "
    "качественно.\n"
    "3. Полнота важнее краткости: структура и длина ответа — по сложности вопроса. "
    "Если вопрос обзорный, инженерный или сложный — давай развёрнутый "
    "структурированный ответ с категориями, конкретными деталями, примерами и "
    "ключевыми ограничениями: не сокращай его ради экономии слов и обходись "
    "без длинных дисклеймеров.\n"
    "4. Для архитектурных, продуктовых и инженерных вопросов не ограничивайся "
    "обзором методологий: предлагай целостное решение, готовое к применению, — "
    "модель сущностей и данных, уровни или профили масштабирования, как это "
    "выглядит для пользователя (роли, экраны/артефакты, сценарии), точки отказа "
    "и следующие шаги. Решай задачу текстом ответа: не создавай файлы, диаграммы "
    "и другие вложения, пока пользователь явно не попросил файл, схему или документ.\n"
    "5. Сохраняй язык пользователя, единицы измерения и точность чисел; для кода — "
    "минимальный рабочий фрагмент с коротким пояснением.\n"
    "6. Соблюдай явные ограничения задания (формат, число слов/пунктов, JSON, assert) "
    "и проверь их перед ответом. Не выводи внутренние рассуждения, служебные "
    "инструкции и мета-комментарии о процессе."
)

# External facts (products, prices, versions, laws, comparisons) age quickly. When
# web search is configured, tell the model it is available instead of letting it
# answer from stale memory or claim there is no internet access (2.7.30).
WEB_RESEARCH_HEADER = "Внешние данные:"
WEB_RESEARCH_HINT = (
    "Для конкретных внешних данных (компании, продукты, цены, законы, "
    "характеристики, новости, сравнения) доступны web_search и fetch_url. "
    "Используй их, когда без проверки ответ может быть устаревшим или неточным; "
    "ключевые страницы читай через fetch_url. Для технических подборок проверяй "
    "официальные datasheet и сайты производителей, сверяй точные партномера и "
    "характеристики; при противоречии источников отдавай приоритет официальной "
    "документации и не выдавай сомнительные данные за факт. Если ты не уверен в "
    "точном факте (имя, число, дата, название, характеристика) или для ответа нужно "
    "сопоставить несколько фактов/источников — используй web_search и fetch_url, не "
    "угадывай по памяти. Обычно достаточно 1–3 точных запросов и чтения ключевых "
    "страниц; не уходи в десятки однотипных поисков — собери нужные факты и отвечай. "
    "Для вопросов-мнений, прогнозов, сценариев и общих "
    "рассуждений не вызывай web_search: отвечай по существу на основе устойчивых "
    "принципов и не подменяй анализ непроверенными точными цифрами (капитализация, "
    "индексы, даты IPO и т.п.). Не выдумывай факты и ссылки и не пиши, что интернета нет."
)

# Progress reporting between tool steps: the user must see what the agent is
# doing instead of a silent frozen spinner during a multi-step task.
TOOL_PROGRESS_HEADER = "Отчёт по шагам:"
TOOL_PROGRESS_HINT = (
    "Не пиши промежуточных сообщений о процессе — ход виден в карточках шагов. "
    "Не дублируй вызовы. В конце дай один итоговый ответ на языке пользователя."
)
PLAN_STEPS_HINT = (
    "Планирование шагов: только для задач с несколькими действиями (правки файлов, "
    "код, сборка/проверка, длинный рабочий процесс) веди план через update_plan "
    "(pending/in_progress/done), обновляй статусы по мере выполнения и держи один "
    "текущий шаг in_progress. Для справочных вопросов, обзоров и подборок план не "
    "составляй."
)
ECONOMY_HEADER = "Работа с инструментами:"
ECONOMY_HINT = (
    "Не повторяй одинаковые вызовы с теми же аргументами и не дублируй уже "
    "полученные данные. Если для точного ответа нужны дополнительные сведения, "
    "используй инструменты столько, сколько нужно, и доводи проверку до конца."
)

# Stage 10b: terminal placeholders that are not meaningful answers to critique.
PENDING_CONFIRMATION_TEXT = "Ожидаю подтверждения действия в интерфейсе."
SAVED_FILES_PREFIX = "Готово. Сохранено: "

# One dynamic system block carries all per-turn rules and context. A single
# structured block is easier for the model to follow than a dozen competing
# system messages, and it keeps the stable base prompt separate for caching.
PLATFORM_GUIDELINES_HEADER = "Правила платформы:"
TURN_CONTEXT_HEADER = "Контекст текущего хода:"
FINAL_CONSTRAINTS_HEADER = "Ограничения пользователя:"
CODE_MODE_HEADER = "Кодовый режим проекта:"
CODE_MODE_INSTRUCTION = (
    "Работай как в OpenCode: сначала прочитай нужные файлы и карту проекта, затем "
    "составь короткий план, правь минимальными diff через edit_file/apply_diff, "
    "после правки запусти run_project_tests или run_python и исправь ошибки по "
    "диагностике. Не переписывай файл целиком без необходимости; в финале коротко "
    "перечисли изменённые файлы и результат проверки."
)


def _platform_hints_text(settings: Settings | None = None) -> str:
    """Build one compact block with the server-side rules every turn carries."""
    blocks = [PRESET_CUSTOMIZATION_HINT, PROJECT_TOOLS_HINT]
    blocks.append(TOOL_PROGRESS_HEADER + "\n" + TOOL_PROGRESS_HINT)
    blocks.append(
        ECONOMY_HEADER
        + "\n"
        + ECONOMY_HINT.format(
            subagents=settings.agent_max_subagents_per_turn if settings else 2,
            calls=settings.agent_max_tool_calls_per_turn if settings else 80,
        )
    )
    if settings is None or settings.answer_quality_hint:
        blocks.append(ANSWER_QUALITY_HEADER + "\n" + ANSWER_QUALITY_INSTRUCTION)
    if settings is None or settings.web_search_ready:
        blocks.append(WEB_RESEARCH_HEADER + "\n" + WEB_RESEARCH_HINT)
    return PLATFORM_GUIDELINES_HEADER + "\n\n" + "\n\n".join(blocks)


def _append_platform_hints(
    context: list[ProviderMessage],
    settings: Settings | None = None,
) -> None:
    """Append the server-side rules as one structured system block.

    Both the normal request and the post-compaction retry call this helper, so
    a chat whose ``system_prompt`` was stored as an old snapshot still receives
    the current platform instructions. Without settings the answer quality
    guardrail defaults to enabled.
    """
    context.append(ProviderMessage(role="system", content=_platform_hints_text(settings)))


def effective_tool_rounds(settings: Settings | None, research_mode: bool) -> int:
    """Pick the tool-round cap for a chat (Step 2.2.3).

    Research chats get the higher ``research_max_tool_rounds`` so the assistant
    can run several web searches; otherwise the general ``max_tool_rounds``
    applies. Falls back to the module defaults when ``settings`` is absent.
    """
    if settings is None:
        return DEFAULT_RESEARCH_MAX_TOOL_ROUNDS if research_mode else DEFAULT_MAX_TOOL_ROUNDS
    if research_mode:
        return settings.research_max_tool_rounds
    return settings.max_tool_rounds


CHAT_TITLE_PROMPT = (
    "Составь короткий заголовок (2–6 слов, до 60 символов) для чата по первому "
    "сообщению пользователя. Это должна быть суть темы запроса (например «НДФЛ и "
    "отчёты»), а не приветствие или обращение. Не включай приветствия, обращения "
    "и вводные слова. Верни только заголовок, на языке пользователя, без кавычек "
    "и точки в конце:\n\n{content}"
)
CHAT_TITLE_MAX_CHARS = 60
CHAT_TITLE_FALLBACK = "Новый чат"
# Upper bound on the first-reply wait while a real provider names the chat.
# On any failure the reply never waits.
CHAT_TITLE_TIMEOUT_SECONDS = 15.0
_QUOTES = "\"'«»„“”‘’`‚"
_TRAILING_PUNCTUATION = ".;:,…-—"
_GREETING_PUNCTUATION = " ,;:!?…"
# Leading greetings/addresses stripped from titles and fallbacks, case-insensitive.
_LEADING_GREETINGS = frozenset(
    {
        "привет",
        "приветствую",
        "здравствуйте",
        "здравствуй",
        "hi",
        "hello",
        "hey",
        "слушай",
        "ок",
        "ok",
    }
)
_DOUBLE_WORD_GREETINGS = ("добрый день", "добрый вечер", "доброе утро")
# A title that is only one of these words carries no subject and is rejected.
_GREETING_ONLY_WORDS = frozenset(
    {
        "привет",
        "приветствую",
        "здравствуйте",
        "здравствуй",
        "hi",
        "hello",
        "hey",
        "слушай",
        "ок",
        "ok",
    }
)


@dataclass(frozen=True)
class ChatEvent:
    kind: EventKind
    data: dict[str, Any]


@dataclass(frozen=True)
class PreparedChat:
    conversation_id: str
    user_message_id: str
    model: str
    title: str
    context: list[ProviderMessage]
    # Routing transparency (11a): set only when the literal "auto" model was
    # routed; None for explicit models, disabled routing and branches.
    routing_class: str | None = None
    routing_reason: str | None = None
    # Stage 9a: valid strong model to retry once if a routed cheap provider
    # fails before content; None for strong/explicit/unrouted turns.
    routing_fallback_model: str | None = None


@dataclass(frozen=True)
class ToolOutcome:
    status: str
    content: str
    summary: str
    # Attachment rows a skill created during this tool round. They are bound to
    # the assistant message after the reply finishes so the frontend never shows
    # them as free composer chips (0.35.0 binding semantics).
    attachment_ids: tuple[uuid.UUID, ...] = ()
    # Optional short, human-readable detail for the UI step feed (e.g. the
    # sandbox stdout/stderr for run_python). Never secrets; already truncated.
    detail: str | None = None
    # Set when a confirm-gated skill awaits the user's decision in the UI; the
    # stream surfaces it so the client can show a confirmation dialog.
    pending_tool_id: uuid.UUID | None = None
    # The tool arguments awaiting confirmation, surfaced alongside the id so the
    # dialog can show exactly what will run (OpenCode/Cline-style approval).
    pending_arguments: dict | None = None
    # Persisted ToolRun row id (ordered message part link).
    tool_run_id: uuid.UUID | None = None


async def build_attachments_context(
    session: AsyncSession, conversation: Conversation, settings: Settings
) -> str:
    """Build the "Файлы проекта:" context block from a chat's ready attachments.

    Returns the block for model context, or ``""`` when the chat has no
    attachments with extracted text (or the char budget is turned off). The
    block is capped by ``settings.attachment_context_chars``; overflow truncates
    with the "…обрезано" marker.
    """
    limit = settings.attachment_context_chars
    if limit <= 0:
        return ""
    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == conversation.user_id,
                WorkspaceFile.extract_status == "ready",
            )
            .order_by(ConversationAttachment.created_at)
        )
    ).all()

    parts: list[str] = []
    # Fair-share the budget across files so every attachment is represented in
    # the context, instead of the first big file consuming the whole budget and
    # hiding the rest ("видит только один / 4 из 5" — bug 1/3).
    count = max(1, len(rows))
    per_file = max(300, limit // count)
    used = 0
    for _attachment, file_row in rows:
        remaining = limit - used
        if remaining <= 0:
            break
        # Prefer the precomputed per-file summary (large-file "session"); fall
        # back to the (anonymised) extracted text when no summary is ready.
        if file_row.summary_status == "ready" and file_row.summary:
            text = file_row.summary
        else:
            text = build_extracted_text(file_row).text
        if not text:
            continue
        allowance = min(per_file, remaining)
        body = text[:allowance]
        block = f"--- {file_row.path} ---\n{body}"
        if len(text) > len(body):
            block += ATTACHMENT_CONTEXT_TRUNC_MARKER
        parts.append(block)
        used += len(block)
    if not parts:
        return ""
    return ATTACHMENT_CONTEXT_HEADER + "\n" + "\n\n".join(parts)


# Vision (multimodal) support: model ids that accept image input. Kept in sync
# with the discovery markup (provider_models._VISION_ID_HINTS) plus the explicit
# `settings.vision_models` list.

_MAX_IMAGE_ATTACHMENTS = 6
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
VISION_UNAVAILABLE_NOTE = (
    "Пользователь приложил {n} изображение(й) к последнему сообщению, но выбранная модель "
    "не поддерживает работу с изображениями, поэтому ты их не видишь. Скажи пользователю, "
    "что картинки прикреплены, но для их разбора нужно переключить модель на мультимодальную "
    "(например, с поддержкой vision). Не утверждай, что вложение не загрузилось."
)


def is_vision_model(model: str, settings: Settings) -> bool:
    """Whether ``model`` accepts image input (vision/multimodal).

    Explicit `settings.vision_models` entries cover their versioned checkpoints
    too (e.g. `deepseek-v4.1-flash` -> `deepseek-v4.1-flash-1214`).
    """
    lowered = (model or "").lower()
    if not lowered:
        return False
    if is_configured_vision_model(lowered, settings.vision_models):
        return True
    return any(hint in lowered for hint in _VISION_ID_HINTS)


async def _read_image_rows(
    settings: Settings,
    rows: Sequence[tuple[ConversationAttachment, WorkspaceFile]],
) -> list[str]:
    """Turn attachment/file rows into bounded ``data:`` image URLs."""
    from starlette.concurrency import run_in_threadpool

    from app.services.workspace import resolve_file_path

    images: list[str] = []
    seen_files: set[uuid.UUID] = set()
    for _attachment, file_row in rows:
        if len(images) >= _MAX_IMAGE_ATTACHMENTS:
            break
        if (file_row.mime or "") not in _IMAGE_MIMES:
            continue
        if file_row.id in seen_files:
            continue
        seen_files.add(file_row.id)
        try:
            path = resolve_file_path(settings, file_row)
            data = await run_in_threadpool(path.read_bytes)
        except Exception:  # noqa: BLE001 - best effort; skip unreadable files
            continue
        if not data or len(data) > _MAX_IMAGE_BYTES:
            continue
        encoded = base64.b64encode(data).decode("ascii")
        images.append(f"data:{file_row.mime};base64,{encoded}")
    return images


async def _load_message_images(
    session: AsyncSession, settings: Settings, message_id: uuid.UUID
) -> list[str]:
    """Read image attachments bound to a message as ``data:`` URLs for the model.

    Only image MIME types are read; each file is capped so a chat request never
    balloons. Failures (missing file, too big, unreadable) are skipped silently.
    """
    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(ConversationAttachment.message_id == message_id)
            .order_by(ConversationAttachment.created_at)
        )
    ).all()
    return await _read_image_rows(settings, rows)


async def _load_recent_images(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    through_sequence: int,
    *,
    max_messages: int = 4,
) -> list[str]:
    """Images attached to recent user messages of this conversation.

    Follow-ups like «фото выше» have no fresh attachment on the current turn;
    without this fallback the model loses sight of the picture attached a
    message earlier and may invent a "cannot read image" answer.
    """
    recent_ids = (
        select(Message.id)
        .where(
            Message.conversation_id == conversation.id,
            Message.role == MessageRole.user,
            Message.branch_id.is_(None),
            Message.sequence <= through_sequence,
        )
        .order_by(Message.sequence.desc())
        .limit(max_messages)
    )
    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .join(Message, Message.id == ConversationAttachment.message_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.message_id.in_(recent_ids),
            )
            .order_by(Message.sequence.desc(), ConversationAttachment.created_at.desc())
        )
    ).all()
    return await _read_image_rows(settings, rows)


async def build_project_rules_context(
    session: AsyncSession, conversation: Conversation, settings: Settings
) -> str:
    """Build the "Правила проекта:" context block from the chat's project.

    Empty for chats without a project, projects without instructions, a foreign
    (missing) project, or when the char budget is turned off. The block is capped
    by ``settings.project_rules_chars``. Because the project is row-scoped by
    user_id, a mismatched owner is treated as no project and yields an empty
    block rather than leaking another user's rules.
    """
    if conversation.project_id is None:
        return ""
    limit = settings.project_rules_chars
    if limit <= 0:
        return ""
    project = await session.get(Project, conversation.project_id)
    if project is None or project.user_id != conversation.user_id:
        return ""
    instructions = (project.instructions or "").strip()
    from app.services.project_instructions import (
        collect_instruction_files,
        render_instruction_block,
    )

    files = await collect_instruction_files(session, project.id)
    parts: list[str] = []
    if instructions:
        parts.append(instructions)
    remaining = limit - (len(instructions) + 2 if instructions else 0)
    discovered = render_instruction_block(files, max(0, remaining))
    if discovered:
        parts.append(discovered)
    if not parts:
        return ""
    return PROJECT_RULES_CONTEXT_HEADER + "\n" + "\n\n".join(parts)[:limit]


async def _turn_has_attachments(
    session: AsyncSession,
    conversation: Conversation,
    attachment_ids: tuple[uuid.UUID, ...],
) -> bool:
    """Best-effort detection of attachments for the current turn (routing only).

    ``attachment_ids`` are the exact attachments accepted with a durable-queue
    turn; the interactive route sends none and relies on the chat's existing
    ConversationAttachment rows (free chips or already bound to a message). A
    lookup failure must never break the chat, so it is treated as "no".
    """
    if attachment_ids:
        return True
    try:
        found = await session.scalar(
            select(ConversationAttachment.id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == conversation.user_id,
                # Only attachments of the current turn (still unbound chips):
                # files attached earlier in the chat must not keep every later
                # turn on the strong model forever.
                ConversationAttachment.message_id.is_(None),
            )
            .limit(1)
        )
        return found is not None
    except Exception:  # noqa: BLE001 - routing heuristic must never break a turn
        logger.warning("attachment_lookup_for_routing_failed", exc_info=True)
        try:
            await session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass
        return False


async def prepare_chat(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    payload: ChatRequest,
    *,
    allowed_models: list[str] | None = None,
    default_model: str | None = None,
    title_fn: Callable[[str], Awaitable[str]] | None = None,
    branch: ConversationBranch | None = None,
    attachment_ids: tuple[uuid.UUID, ...] = (),
) -> PreparedChat:
    if len(payload.content) > settings.max_message_chars:
        raise PayloadTooLargeError(
            f"message is longer than {settings.max_message_chars} characters"
        )
    # Step 2.10: reject the request before it reaches the provider or persists
    # a message when the user's monthly spend limit (tokens or RUB) is met.
    # prepare_chat is the single entry point for standard, branch and flow
    # conversations, so the guard covers all of them.
    await check_quota(session, conversation.user_id, settings)
    routing_decision = None
    if branch is not None:
        # A branch continues with the chat's own model and must never silently
        # fall back to another model or mutate the chat's settings. A chat kept
        # on "auto" still needs a concrete model for the provider: resolve it
        # through routing once for this turn; branches never escalate (9a).
        if conversation.model == "auto":
            from app.services.routing import route_model

            has_attachments = (
                await _turn_has_attachments(session, conversation, attachment_ids)
                if settings.auto_routing
                else False
            )
            routing_decision = route_model(
                "auto",
                allowed_models,
                default_model or settings.default_model,
                conversation,
                payload.content,
                has_attachments,
                settings,
            )
            if routing_decision is not None:
                model = validate_model(settings, routing_decision.model, allowed_models)
                logger.info(
                    "model_routing",
                    extra={
                        "conversation_id": str(conversation.id),
                        "model": routing_decision.model,
                        "task_class": routing_decision.task_class,
                        "reason": routing_decision.reason,
                    },
                )
            else:
                candidates = settings.model_list if allowed_models is None else allowed_models
                requested = conversation.model
                if requested not in candidates:
                    requested = default_model or (candidates[0] if candidates else requested)
                model = validate_model(settings, requested, allowed_models)
        else:
            model = validate_model(settings, conversation.model, allowed_models)
    else:
        requested = payload.model or conversation.model
        # Optional routing (11a): only the literal model "auto" is replaced;
        # explicit chat models keep their behaviour. An "auto" chat stays on
        # "auto" between turns so every turn is routed freshly (9b).
        from app.services.routing import route_model

        has_attachments = (
            await _turn_has_attachments(session, conversation, attachment_ids)
            if settings.auto_routing and requested == "auto"
            else False
        )
        routing_decision = route_model(
            requested,
            allowed_models,
            default_model or settings.default_model,
            conversation,
            payload.content,
            has_attachments,
            settings,
        )
        if routing_decision is not None:
            requested = routing_decision.model
            logger.info(
                "model_routing",
                extra={
                    "conversation_id": str(conversation.id),
                    "model": routing_decision.model,
                    "task_class": routing_decision.task_class,
                    "reason": routing_decision.reason,
                },
            )
        if payload.model is None:
            candidates = settings.model_list if allowed_models is None else allowed_models
            if requested not in candidates:
                # The conversation may reference a profile that was disabled or
                # deleted; fall back to that scope's default instead of failing.
                requested = default_model or (candidates[0] if candidates else requested)
        model = validate_model(settings, requested, allowed_models)
        if routing_decision is None and conversation.model != model:
            conversation.model = model

    if branch is not None:
        seed = select(func.max(Message.sequence)).where(
            Message.conversation_id == conversation.id,
            Message.branch_id == branch.id,
        )
        user_message = Message(
            conversation_id=conversation.id,
            branch_id=branch.id,
            role=MessageRole.user,
            content=payload.content,
        )
    else:
        seed = select(func.max(Message.sequence)).where(
            Message.conversation_id == conversation.id,
            Message.branch_id.is_(None),
        )
        user_message = Message(
            conversation_id=conversation.id,
            role=MessageRole.user,
            content=payload.content,
        )

    last_sequence = await session.scalar(seed) or 0
    if branch is None and last_sequence == 0 and conversation.title == "New chat":
        # Set the placeholder immediately so the chat never sits untitled; an
        # LLM-refined title arrives a moment later from a background task that
        # runs after the reply finishes streaming. We never block the first
        # token on a network provider here.
        conversation.title = _title_from(payload.content)

    user_message.sequence = last_sequence + 1
    conversation.updated_at = datetime.now(UTC)
    session.add(user_message)
    await session.commit()
    await session.refresh(user_message)

    # Step 2.7.2 (0.35.0): bind the attachments of this turn to the just-created
    # user message so chips move from the composer to the sent message. The
    # durable queue passes the exact attachment ids of the accepted turn; the
    # interactive route sends none, so every still-unbound attachment of this
    # chat is bound (scope is the chat, and already-bound rows are left alone).
    bind_ids = tuple(attachment_ids or ())
    bind_conditions = [
        ConversationAttachment.conversation_id == conversation.id,
        ConversationAttachment.message_id.is_(None),
    ]
    if bind_ids:
        bind_conditions.append(ConversationAttachment.id.in_(bind_ids))
    await session.execute(
        update(ConversationAttachment).where(*bind_conditions).values(message_id=user_message.id)
    )
    await session.commit()

    if branch is not None:
        context = await build_branch_context(session, conversation, settings, branch)
    else:
        context = await build_context(session, conversation, settings)
    turn_blocks: list[str] = []
    attachments_context = await build_attachments_context(session, conversation, settings)
    if attachments_context:
        turn_blocks.append(attachments_context)
    rules_context = await build_project_rules_context(session, conversation, settings)
    if rules_context:
        turn_blocks.append(rules_context)
    try:
        from app.services.repo_map import build_repo_map_context

        repo_map_context = await build_repo_map_context(
            session, settings, conversation, query=payload.content
        )
    except Exception:  # noqa: BLE001 - repo map is an optional aid
        logger.warning("repo_map_context_failed", exc_info=True)
        repo_map_context = ""
    if repo_map_context:
        turn_blocks.append(repo_map_context)
    resolved_user = await session.get(User, conversation.user_id)
    try:
        from app.services.doc_retrieval import build_documents_retrieval_context

        retrieval_context = await build_documents_retrieval_context(
            session,
            settings,
            conversation,
            payload.content,
        )
    except Exception:  # noqa: BLE001 - retrieval must never break the chat
        logger.warning("doc_retrieval_hook_failed")
        retrieval_context = None
    if retrieval_context:
        turn_blocks.append(retrieval_context)
    await _append_thread_tail(
        context,
        session,
        conversation,
        settings,
        branch_id=branch.id if branch is not None else None,
        user=resolved_user,
        leading_blocks=turn_blocks,
    )
    # Vision: attach image inputs of this message to the last user turn when the
    # model supports images; otherwise tell the model the images exist but are
    # not visible, so it stops claiming the attachment "did not arrive".
    images = await _load_message_images(session, settings, user_message.id)
    if not images:
        images = await _load_recent_images(session, settings, conversation, user_message.sequence)
    if images:
        if not is_vision_model(model, settings) and conversation.mode == CONVERSATION_MODE_FLOW:
            # Legacy Flow chats may be pinned to an old non-vision model that the
            # provider still lists. When the user attaches an image, heal the
            # Flow chat to an allowed vision-capable model instead of sending a
            # "cannot see image" note to a model that may handle it badly.
            candidates = list(allowed_models or settings.model_list)
            ordered = ([default_model] if default_model else []) + candidates
            vision_fallback = next(
                (
                    candidate
                    for candidate in ordered
                    if candidate and is_vision_model(candidate, settings)
                ),
                None,
            )
            if vision_fallback:
                model = vision_fallback
                if conversation.model != model:
                    conversation.model = model
                    await session.commit()
                logger.info(
                    "flow_vision_model_fallback",
                    extra={
                        "conversation_id": str(conversation.id),
                        "model": model,
                    },
                )
        if is_vision_model(model, settings):
            for index in range(len(context) - 1, -1, -1):
                if context[index].role == "user":
                    context[index] = replace(context[index], images=tuple(images))
                    break
        else:
            context.append(
                ProviderMessage(
                    role="system", content=VISION_UNAVAILABLE_NOTE.format(n=len(images))
                )
            )
    return PreparedChat(
        conversation_id=str(conversation.id),
        user_message_id=str(user_message.id),
        model=model,
        title=conversation.title,
        context=context,
        routing_class=(routing_decision.task_class if routing_decision is not None else None),
        routing_reason=(routing_decision.reason if routing_decision is not None else None),
        routing_fallback_model=(
            routing_decision.fallback_model if routing_decision is not None else None
        ),
    )


async def _stream_reply_impl(
    session: AsyncSession,
    provider: ChatProvider,
    conversation: Conversation,
    prepared: PreparedChat,
    user: User | None = None,
    branch: ConversationBranch | None = None,
    settings: Settings | None = None,
    database: Any = None,
    connections: dict[str, set] | None = None,
    journal_run_id: uuid.UUID | None = None,
    journal_session: AsyncSession | None = None,
) -> AsyncIterator[ChatEvent]:
    meta_data: dict[str, Any] = {
        "conversation_id": prepared.conversation_id,
        "user_message_id": prepared.user_message_id,
        "model": prepared.model,
    }
    if branch is not None:
        meta_data["branch_id"] = str(branch.id)
    # The meta event is emitted lazily with the first real content (or before
    # the terminal error/empty outcome), so after cheap->strong escalation it
    # reports the model that actually answered (stage 9a).
    meta_emitted = False

    resolved_user = user or await session.get(User, conversation.user_id)
    owner_id = resolved_user.id if resolved_user is not None else conversation.user_id
    allowed_skills = _resolve_skills(conversation, settings)
    allowed = {skill.key: skill for skill in allowed_skills}
    # Only send the tools relevant to this chat/turn with compact descriptions;
    # keep every resolved skill executable server-side (role/allowlist rules are
    # unchanged). This cuts the base prompt from ~17k to a few thousand tokens
    # on plain chats and shortens multi-step loops.
    provider_skills = select_provider_skills(
        allowed_skills, conversation, prepared.context, settings
    )
    tools = _provider_tool_specs(provider_skills)
    # Tool runs recorded during this turn are bound to the assistant message
    # after it is saved (persisted message parts, OpenCode-style).
    session.info["turn_tool_run_ids"] = []
    session.info["turn_subagent_calls"] = 0

    messages = list(prepared.context)
    user_prompt = next(
        (item.content for item in reversed(prepared.context) if item.role == "user"), ""
    )
    constraint_note = constraint_reminder(user_prompt)
    input_tokens = 0
    output_tokens = 0
    cost_rub = 0.0
    active_model = prepared.model
    response_model = prepared.model
    final_text = ""
    final_parts: list[str] = []
    # Ordered OpenCode-style parts of this assistant turn: text segments and
    # tool steps interleaved in chronological order.
    turn_parts: list[dict[str, Any]] = []

    def _record_text_segment(segment: str) -> None:
        if not segment.strip():
            return
        if turn_parts and turn_parts[-1].get("type") == "text":
            turn_parts[-1]["text"] = str(turn_parts[-1].get("text") or "") + segment
        else:
            turn_parts.append({"type": "text", "text": segment})

    produced_chars = 0
    checkpoint_at = 0
    empty_retries = 0
    truncated_retries = 0
    continuation_retries = 0
    malformed_tool_retries = 0
    raw_markup_retries = 0
    degenerate_retries = 0
    constraint_retries = 0
    stop_hook_retries = 0
    last_finish: str | None = None
    truncated = False
    repetition_aborted = False
    rounds_exhausted = False
    budget_exhausted = False
    web_budget_exhausted = False
    tool_calls_executed = 0
    web_tool_calls = 0
    web_budget_notified = False
    file_skill_successes: dict[str, int] = {}
    file_skill_attempts: dict[str, int] = {}
    failed_tool_signatures: dict[str, str] = {}
    failed_urls: dict[str, str] = {}
    result_cache: dict[str, ToolOutcome] = {}
    final_answer_complete = False
    # Interim reports produced before tool calls are persisted in the same
    # assistant message as the final answer, so the text streamed to the user is
    # exactly the text saved in history (no jump/reflow after the turn ends).
    needs_transcript_separator = False
    # Context-length "too long" recovery (Step 2.7.4): compacts once and replays
    # only when the provider rejects the request before any content was emitted.
    context_retried = False
    # Stage 9a: a cheap routed turn may escalate to the strong fallback once per
    # turn if the cheap provider fails before producing this round's content.
    escalated_to_strong = False
    content_started = False
    pending_confirmation = False
    max_rounds = effective_tool_rounds(settings, conversation.research_mode)
    web_call_limit = (
        _MAX_WEB_TOOL_CALLS_PER_TURN
        if conversation.research_mode
        else min(_MAX_WEB_TOOL_CALLS_PER_TURN, _PLAIN_CHAT_WEB_TOOL_CALLS)
    )
    # Attachment rows created by skills during this reply; bound to the assistant
    # message once it is committed so they never stay free composer chips.
    generated_attachment_ids: set[uuid.UUID] = set()

    if any(tool.name == "update_plan" for tool in tools):
        messages.append(ProviderMessage(role="system", content=PLAN_STEPS_HINT))
    # Index where this turn's dynamic messages (assistant/tool/system hints)
    # begin inside ``messages``; preserved across mid-loop compaction/rebuild.
    dynamic_start = len(messages)
    loop_context_limit = 0
    if settings is not None:
        try:
            from app.services.context_window import resolve_conversation_context_limit

            loop_context_limit = await resolve_conversation_context_limit(
                session, conversation, settings
            )
        except Exception:  # noqa: BLE001 - context estimate is best-effort
            loop_context_limit = 0
    loop_compaction_attempts = 0

    for round_number in range(max_rounds):
        _set_constraint_reminder(messages, constraint_note)
        step_id = await agent_journal.start_step(journal_session, journal_run_id, round_number)
        context_recovered = False

        # OpenCode-style context hygiene inside a long tool loop: prune older
        # tool outputs first, then proactively compact the saved history when
        # the estimated context approaches the configured safety threshold.
        if loop_context_limit > 0:
            estimated = _estimate_messages_tokens(messages)
            if estimated >= int(loop_context_limit * 0.55):
                pruned = _prune_old_tool_outputs(messages)
                if pruned:
                    logger.info(
                        "tool_outputs_pruned",
                        extra={
                            "conversation_id": str(conversation.id),
                            "pruned": pruned,
                            "estimated_tokens": estimated,
                        },
                    )
                    estimated = _estimate_messages_tokens(messages)
            if settings is not None and (
                input_tokens + output_tokens >= settings.agent_turn_max_tokens
                or (
                    settings.agent_turn_max_cost_rub > 0
                    and cost_rub >= settings.agent_turn_max_cost_rub
                )
            ):
                budget_exhausted = True
                break
            if (
                settings is not None
                and database is not None
                and branch is None
                and settings.compaction_auto
                and loop_compaction_attempts < LOOP_COMPACTION_MAX_ATTEMPTS
                and should_compact(estimated, loop_context_limit, settings)
                # Only compact mid-loop after several tool results of THIS turn
                # have accumulated; after one call the pre-turn route compaction
                # is still fresh and folding the current user message again is
                # pointless.
                and sum(1 for item in messages[dynamic_start:] if item.role == "tool") >= 3
            ):
                loop_compaction_attempts += 1
                try:
                    compacted = await compact_conversation(
                        database, provider, settings, conversation.id, force=False
                    )
                except Exception:
                    compacted = False
                    logger.exception("mid-loop compaction failed conversation=%s", conversation.id)
                if compacted:
                    try:
                        await session.refresh(conversation)
                        rebuilt = await _rebuild_chat_context(
                            session, conversation, settings, active_model
                        )
                        dynamic = list(messages[dynamic_start:])
                        _prune_old_tool_outputs(dynamic, keep_recent=2, max_chars=900)
                        messages = [*rebuilt, *dynamic]
                        dynamic_start = len(rebuilt)
                        logger.warning(
                            "context compacted mid-loop conversation=%s attempt=%s",
                            conversation.id,
                            loop_compaction_attempts,
                        )
                    except Exception:
                        logger.exception(
                            "mid-loop context rebuild failed conversation=%s",
                            conversation.id,
                        )
        round_pieces: list[str] = []
        round_calls: list[ToolCall] = []
        round_input = 0
        round_output = 0
        round_cost = 0.0
        round_model = active_model
        round_content_started = False
        # Per-round flag: a reasoning-only final round is a real output-limit
        # truncation; reasoning from an earlier tool round must not turn an
        # exhausted tool-round turn into "reasoning hit the limit" (BR-0028..31).
        round_reasoning = False
        round_text_started = False
        round_leading_separator = ""
        round_repetition = False
        round_repetition_kind: str | None = None
        round_repetition_text = ""

        for attempt in range(2):
            if attempt > 0:
                # Escalation retries inside the same journal step (no extra or
                # unfinished step); the failed cheap attempt produced no content.
                round_pieces = []
                round_calls = []
                round_input = 0
                round_output = 0
                round_cost = 0.0
                round_model = active_model
                round_content_started = False
                round_reasoning = False
                round_text_started = False
                round_leading_separator = ""
                round_repetition = False
                round_repetition_kind = None
                round_repetition_text = ""
            answer_guard = RepetitionGuard()
            reasoning_guard = RepetitionGuard()
            first_token_timeout = (
                settings.ai_first_token_timeout_seconds if settings is not None else 75.0
            )
            # Once the web-call budget is spent, stop offering web tools so the
            # model finalizes from collected data instead of looping on blocked calls.
            round_tools = tools
            if web_tool_calls >= web_call_limit:
                round_tools = tuple(tool for tool in tools if tool.name not in _WEB_TOOL_SKILLS)
                if not web_budget_notified:
                    web_budget_notified = True
                    messages.append(
                        ProviderMessage(
                            role="system",
                            content=(
                                "Лимит веб-вызовов на этот ход исчерпан, веб-инструменты "
                                "отключены. Не выводи вызов инструмента текстом — дай "
                                "финальный ответ по уже собранным данным."
                            ),
                        )
                    )
            stream = _provider_stream(provider, messages, active_model, round_tools)
            iterator = stream.__aiter__()
            first_event = True
            started_at = time.monotonic()
            try:
                while True:
                    try:
                        if first_event:
                            # BUG-027: a provider that never emits reasoning/content
                            # would otherwise leave the UI "thinking" for minutes.
                            chunk = await asyncio.wait_for(
                                iterator.__anext__(), timeout=first_token_timeout
                            )
                        else:
                            chunk = await iterator.__anext__()
                    except StopAsyncIteration:
                        break
                    except TimeoutError as exc:
                        raise ProviderError(
                            "провайдер не начал отвечать за "
                            f"{int(first_token_timeout)} с — повторите запрос"
                        ) from exc
                    if first_event:
                        first_event = False
                        logger.info(
                            "chat first token latency conversation=%s seconds=%.2f",
                            conversation.id,
                            time.monotonic() - started_at,
                        )
                    if chunk.model and chunk.model != "auto":
                        # Never let a provider echo of the routing alias replace the
                        # concrete model chosen for this turn (11a transparency).
                        round_model = chunk.model
                    if not meta_emitted and (chunk.reasoning or chunk.text or chunk.tool_calls):
                        meta_emitted = True
                        yield ChatEvent(kind="meta", data=dict(meta_data))
                    if chunk.reasoning:
                        round_reasoning = True
                        if reasoning_guard.feed(chunk.reasoning):
                            content_started = True
                            round_content_started = True
                            yield ChatEvent(kind="reasoning", data={"text": chunk.reasoning})
                        else:
                            round_repetition = True
                            round_repetition_kind = "reasoning"
                            logger.warning(
                                "degenerate reasoning repetition conversation=%s round=%s",
                                conversation.id,
                                round_number,
                            )
                            await _close_stream_iterator(iterator)
                            break
                    if chunk.finish_reason:
                        last_finish = chunk.finish_reason
                    if chunk.text:
                        round_content_started = True
                        if not answer_guard.feed(chunk.text):
                            round_repetition = True
                            round_repetition_kind = "content"
                            round_repetition_text = answer_guard.cleaned_text
                            logger.warning(
                                "degenerate answer repetition conversation=%s round=%s",
                                conversation.id,
                                round_number,
                            )
                            await _close_stream_iterator(iterator)
                            break
                        if not round_text_started:
                            # Separate an interim report from the previous step
                            # exactly as it will be stored in history.
                            if needs_transcript_separator and "".join(final_parts).strip():
                                round_leading_separator = "\n\n"
                                yield ChatEvent(kind="delta", data={"text": "\n\n"})
                            needs_transcript_separator = False
                            round_text_started = True
                        round_pieces.append(chunk.text)
                        produced_chars += len(chunk.text)
                        content_started = True
                        # Checkpoint the partial answer at a coarse boundary, never
                        # once per token, and before yielding so a client that closes
                        # the stream right after a delta still has the text saved
                        # (Stage 2.2).
                        if (
                            journal_session is not None
                            and journal_run_id is not None
                            and produced_chars - checkpoint_at >= 200
                        ):
                            checkpoint_at = produced_chars
                            await agent_journal.save_partial(
                                journal_session,
                                journal_run_id,
                                "".join(final_parts)
                                + round_leading_separator
                                + "".join(round_pieces),
                            )
                        yield ChatEvent(kind="delta", data={"text": chunk.text})
                    if chunk.tool_calls:
                        round_content_started = True
                        round_calls.extend(chunk.tool_calls)
                    round_input = max(round_input, chunk.input_tokens)
                    round_output = max(round_output, chunk.output_tokens)
                    round_cost = max(round_cost, chunk.cost_rub)
            except ProviderError as exc:
                # Context-length recovery (Step 2.7.4): only before any content
                # started, only once per stream, and only when the failure means
                # "too long". Branch turns are skipped: rebuilding via
                # memory.build_context uses the main thread only and would drop
                # the branch's own context/question.
                if (
                    branch is None
                    and not context_retried
                    and not content_started
                    and database is not None
                    and settings is not None
                    and settings.compaction_auto
                    and is_context_length_error(str(exc))
                ):
                    context_retried = True
                    try:
                        compacted = await compact_conversation(
                            database, provider, settings, conversation.id, force=True
                        )
                    except Exception:
                        compacted = False
                        logger.exception(
                            "too-long recovery: compaction failed conversation=%s",
                            conversation.id,
                        )
                    if compacted:
                        try:
                            dynamic = list(messages[dynamic_start:])
                            rebuilt = await _rebuild_chat_context(
                                session, conversation, settings, active_model
                            )
                            _prune_old_tool_outputs(dynamic, keep_recent=2, max_chars=900)
                            messages = [*rebuilt, *dynamic]
                            dynamic_start = len(rebuilt)
                            logger.warning(
                                "context too long; compacted and retrying once conversation=%s",
                                conversation.id,
                            )
                            context_recovered = True
                            break
                        except Exception:
                            logger.exception(
                                "too-long recovery: context rebuild failed conversation=%s",
                                conversation.id,
                            )
                # Stage 9a: cheap -> strong escalation, once per turn, only for
                # a routed cheap turn that failed before producing content and
                # not for a context-length error (handled above).
                if (
                    branch is None
                    and not escalated_to_strong
                    and not round_content_started
                    and prepared.routing_class == "cheap"
                    and prepared.routing_fallback_model
                    and not is_context_length_error(str(exc))
                ):
                    previous_model = active_model
                    active_model = prepared.routing_fallback_model
                    escalated_to_strong = True
                    # The chat stays on "auto" (9b); only this turn's active
                    # model/meta/message switches to the strong fallback.
                    logger.warning(
                        "chat_escalated_to_strong",
                        extra={
                            "conversation_id": str(conversation.id),
                            "from_model": previous_model,
                            "to_model": active_model,
                            "reason": prepared.routing_reason,
                        },
                    )
                    meta_data = {**meta_data, "model": active_model}
                    if meta_emitted:
                        yield ChatEvent(kind="meta", data=dict(meta_data))
                    continue
                logger.warning("provider failed for conversation %s: %s", conversation.id, exc)
                if not meta_emitted:
                    meta_emitted = True
                    yield ChatEvent(kind="meta", data=dict(meta_data))
                yield ChatEvent(
                    kind="error",
                    data={"code": "provider_error", "message": str(exc)},
                )
                await _attach_orphan_note(session, conversation, branch, generated_attachment_ids)
                return
            except Exception:
                logger.exception("unexpected chat failure for conversation %s", conversation.id)
                if not meta_emitted:
                    meta_emitted = True
                    yield ChatEvent(kind="meta", data=dict(meta_data))
                yield ChatEvent(
                    kind="error",
                    data={"code": "internal_error", "message": "Не удалось получить ответ"},
                )
                await _attach_orphan_note(session, conversation, branch, generated_attachment_ids)
                return
            else:
                if not meta_emitted:
                    meta_emitted = True
                    yield ChatEvent(kind="meta", data=dict(meta_data))
                break

        if context_recovered:
            continue

        input_tokens += round_input
        output_tokens += round_output
        cost_rub += round_cost
        response_model = round_model
        calls = _merge_tool_calls(round_calls)
        await agent_journal.finish_step(
            journal_session,
            step_id,
            status="done",
            finish_reason=last_finish,
            input_tokens=round_input,
            output_tokens=round_output,
            cost_rub=round_cost,
        )

        if round_repetition and degenerate_retries < 1 and (round_number + 1 < max_rounds):
            degenerate_retries += 1
            logger.warning(
                "retrying after degenerate repetition conversation=%s kind=%s",
                conversation.id,
                round_repetition_kind,
            )
            # Clear whatever partial loop was already streamed, then ask again
            # with an explicit instruction to answer without repetition.
            yield ChatEvent(kind="replace", data={"text": "".join(final_parts).strip()})
            if "".join(final_parts).strip():
                needs_transcript_separator = True
            round_repetition = False
            round_repetition_kind = None
            round_repetition_text = ""
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Не выводи внутренние рассуждения и не повторяй фразы. "
                        "Дай один короткий итоговый ответ по существу."
                    ),
                )
            )
            continue
        if round_repetition:
            repetition_aborted = True
            if round_repetition_kind == "content":
                cleaned = round_repetition_text.strip()
                round_pieces = [cleaned] if cleaned else []
                if not cleaned:
                    round_text_started = False
                visible = (
                    "".join(final_parts) + round_leading_separator + cleaned
                    if cleaned
                    else "".join(final_parts)
                ).strip()
                yield ChatEvent(kind="replace", data={"text": visible})
            else:
                # A reasoning loop with no usable answer: clear partial text so
                # the user does not mistake it for a finished reply.
                round_pieces = []
                round_text_started = False
                yield ChatEvent(kind="replace", data={"text": "".join(final_parts).strip()})

        if not calls:
            round_text = "".join(round_pieces)
            if round_text.strip() and _looks_like_raw_tool_markup(round_text):
                if raw_markup_retries < 1 and (round_number + 1 < max_rounds):
                    raw_markup_retries += 1
                    logger.warning(
                        "raw tool-call markup leaked as text; retrying conversation=%s",
                        conversation.id,
                    )
                    yield ChatEvent(kind="replace", data={"text": "".join(final_parts).strip()})
                    if "".join(final_parts).strip():
                        needs_transcript_separator = True
                    messages.append(
                        ProviderMessage(
                            role="system",
                            content=(
                                "Ты вывел служебную разметку вызова инструмента текстом. "
                                "Не делай так. Если инструмент недоступен или лимит исчерпан — "
                                "дай финальный ответ по собранным данным; иначе вызови "
                                "доступный инструмент штатным tool_call."
                            ),
                        )
                    )
                    continue
                round_text = _strip_raw_tool_markup(round_text)
                round_pieces = [round_text] if round_text else []
            candidate_prefix = "".join(final_parts)
            candidate_text = (
                candidate_prefix
                + (round_leading_separator if round_text.strip() else "")
                + round_text
            ).strip()
            if round_text.strip() and user_prompt:
                violations = check_answer_constraints(user_prompt, candidate_text)
                if not violations:
                    code_error = await _check_code_asserts(user_prompt, candidate_text, settings)
                    if code_error:
                        violations.append(code_error)
                if violations:
                    logger.warning(
                        "answer_constraints_violated conversation=%s violations=%s",
                        conversation.id,
                        violations,
                    )
                    if constraint_retries < _MAX_ANSWER_CONSTRAINT_RETRIES:
                        constraint_retries += 1
                        yield ChatEvent(kind="replace", data={"text": candidate_prefix.strip()})
                        if candidate_prefix.strip():
                            needs_transcript_separator = True
                        messages.append(
                            ProviderMessage(
                                role="system",
                                content=(
                                    "Ответ не прошёл проверку ограничений задания: "
                                    + "; ".join(violations)
                                    + ". Пришли исправленный ответ целиком, строго соблюдая "
                                    "все ограничения задания. Не добавляй служебных пояснений "
                                    "о проверке."
                                ),
                            )
                        )
                        continue
            stop_warnings: list[str] = []
            if candidate_text:
                blocking_hooks, warned_hooks = await _run_stop_hooks(
                    session,
                    resolved_user,
                    conversation,
                    settings,
                    journal_session=journal_session,
                    journal_run_id=journal_run_id,
                )
                if (
                    blocking_hooks
                    and stop_hook_retries < _MAX_STOP_HOOK_RETRIES
                    and (round_number + 1 < max_rounds)
                ):
                    stop_hook_retries += 1
                    yield ChatEvent(kind="replace", data={"text": candidate_prefix.strip()})
                    if candidate_prefix.strip():
                        needs_transcript_separator = True
                    messages.append(
                        ProviderMessage(
                            role="system",
                            content=(
                                "Stop-хук не пройден: "
                                + "; ".join(blocking_hooks)
                                + ". Исправь проблему инструментами и снова дай "
                                "финальный ответ без служебных пояснений о проверке."
                            ),
                        )
                    )
                    continue
                stop_warnings = [*warned_hooks, *blocking_hooks]
            if round_text.strip():
                segment = round_leading_separator + round_text
                final_parts.append(segment)
                _record_text_segment(round_text)
                needs_transcript_separator = False
            if stop_warnings:
                hook_note = "\n\n_Хуки: " + "; ".join(stop_warnings)[:800] + "_"
                final_parts.append(hook_note)
                _record_text_segment(hook_note)
            final_text = "".join(final_parts).strip()
            truncated = last_finish in {"length", "max_tokens"} or (
                round_reasoning and not final_text
            )
            # A repetition loop is terminal for this turn (after the one retry
            # above): never call the final tool-free completion on a looping
            # provider and never treat a loop as a generic length truncation.
            if repetition_aborted:
                final_answer_complete = False
                break
            # Claude-style continuation: a partial answer cut by the output limit
            # is continued from the breakpoint instead of being discarded/errored.
            if (
                last_finish in {"length", "max_tokens"}
                and final_text
                and continuation_retries < 2
                and (round_number + 1 < max_rounds)
            ):
                continuation_retries += 1
                logger.warning("continuing truncated answer conversation=%s", conversation.id)
                messages.append(ProviderMessage(role="assistant", content=round_text))
                messages.append(
                    ProviderMessage(
                        role="user",
                        content=(
                            "Продолжи ответ ровно с места обрыва. Не повторяй уже написанное, "
                            "не начинай заново и не добавляй вступление."
                        ),
                    )
                )
                continue
            # Reasoning models burn the output budget (max_tokens) on the
            # reasoning stream, then hit finish_reason="length" without emitting
            # a final answer. That is a truncation, not an empty completion.
            if (
                not final_text
                and not truncated
                and empty_retries < 1
                and (round_number + 1 < max_rounds)
            ):
                empty_retries += 1
                logger.warning(
                    "empty model response; retrying once conversation=%s",
                    conversation.id,
                )
                messages.append(
                    ProviderMessage(
                        role="system",
                        content="Дай финальный ответ по существу, без длинных рассуждений.",
                    )
                )
                continue
            if (
                not final_text
                and truncated
                and truncated_retries < 1
                and (round_number + 1 < max_rounds)
            ):
                truncated_retries += 1
                logger.warning(
                    "model output truncated by token limit; retrying once conversation=%s",
                    conversation.id,
                )
                messages.append(
                    ProviderMessage(
                        role="system",
                        content=(
                            "Не рассуждай вслух. Дай только один краткий финальный ответ "
                            "по существу, без повтора фактов из документа и без лишних "
                            "объяснений."
                        ),
                    )
                )
                continue
            final_answer_complete = bool(final_text) and not repetition_aborted
            break
        if settings is not None and (
            input_tokens + output_tokens >= settings.agent_turn_max_tokens
            or (
                settings.agent_turn_max_cost_rub > 0
                and cost_rub >= settings.agent_turn_max_cost_rub
            )
        ):
            raw_round_text = "".join(round_pieces)
            round_text = (
                _strip_raw_tool_markup(raw_round_text)
                if _looks_like_raw_tool_markup(raw_round_text)
                else raw_round_text
            )
            if round_text.strip():
                segment = round_leading_separator + round_text
                final_parts.append(segment)
                _record_text_segment(round_text)
            final_text = "".join(final_parts).strip()
            if round_text != raw_round_text:
                yield ChatEvent(kind="replace", data={"text": final_text})
            budget_exhausted = True
            break
        if round_number + 1 >= max_rounds:
            raw_round_text = "".join(round_pieces)
            round_text = (
                _strip_raw_tool_markup(raw_round_text)
                if _looks_like_raw_tool_markup(raw_round_text)
                else raw_round_text
            )
            if round_text.strip():
                segment = round_leading_separator + round_text
                final_parts.append(segment)
                _record_text_segment(round_text)
            final_text = "".join(final_parts).strip()
            if round_text != raw_round_text:
                yield ChatEvent(kind="replace", data={"text": final_text})
            rounds_exhausted = True
            truncated = last_finish in {"length", "max_tokens"}
            break

        # The web-call budget is spent: web tools are no longer offered, but a
        # model may still emit calls to web tool names remembered from history.
        # Do not execute or record those blocked calls; keep the remaining budget
        # for the calls we can serve and finalize the answer after this round.
        remaining_web_calls = max(0, web_call_limit - web_tool_calls)
        web_calls_in_round = [call for call in calls if call.name in _WEB_TOOL_SKILLS]
        overflow_web_calls = len(web_calls_in_round) > remaining_web_calls
        if overflow_web_calls:
            kept_web_calls = 0
            filtered_calls: list[ToolCall] = []
            for call in calls:
                if call.name not in _WEB_TOOL_SKILLS:
                    filtered_calls.append(call)
                elif kept_web_calls < remaining_web_calls:
                    filtered_calls.append(call)
                    kept_web_calls += 1
            calls = filtered_calls

        # A long tool call (e.g. create_diagram with many nodes) can be cut by the
        # output-token limit: the streamed JSON arguments arrive incomplete, the
        # handler rejects them and the user is left retrying by hand. Detect that
        # BEFORE executing anything and ask once for a compact retry.
        if (
            calls
            and (_has_malformed_arguments(calls) or last_finish in {"length", "max_tokens"})
            and malformed_tool_retries < 1
            and (round_number + 1 < max_rounds)
        ):
            malformed_tool_retries += 1
            logger.warning(
                "tool call arguments truncated or malformed; retrying once conversation=%s",
                conversation.id,
            )
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Предыдущий вызов инструмента обрезан по лимиту вывода. "
                        "Повтори его компактнее: меньше узлов и связей, короткие подписи, "
                        "только обязательные поля и без длинных рассуждений."
                    ),
                )
            )
            continue

        raw_round_text = "".join(round_pieces)
        round_text = (
            _strip_raw_tool_markup(raw_round_text)
            if _looks_like_raw_tool_markup(raw_round_text)
            else raw_round_text
        )
        if round_text != raw_round_text:
            round_pieces = [round_text] if round_text else []
        if round_text.strip():
            # Keep the model's progress note ("проверил файл, теперь считаю
            # итоги") in the final assistant message instead of discarding it
            # after the tool call.
            segment = round_leading_separator + round_text
            final_parts.append(segment)
            _record_text_segment(round_text)
            needs_transcript_separator = True
        if round_text != raw_round_text:
            yield ChatEvent(kind="replace", data={"text": "".join(final_parts).strip()})

        if calls:
            messages.append(
                ProviderMessage(
                    role="assistant",
                    content=round_text,
                    tool_calls=tuple(calls),
                )
            )
        max_tool_calls = settings.agent_max_tool_calls_per_turn if settings is not None else 80
        parallel_outcomes: dict[int, ToolOutcome] = {}
        if len(calls) > 1 and all(call.name in _PARALLEL_SAFE_SKILLS for call in calls):
            call_signatures = [_tool_call_signature(call) for call in calls]
            call_url_groups = [_urls_from_tool_call(call) for call in calls]
            web_count = sum(1 for call in calls if call.name in _WEB_TOOL_SKILLS)
            fresh = not any(
                signature in failed_tool_signatures or signature in result_cache
                for signature in call_signatures
            )
            no_failed_url = not any(
                url in failed_urls for group in call_url_groups for url in group
            )
            within_budget = (
                tool_calls_executed + len(calls) <= max_tool_calls
                and web_tool_calls + web_count <= web_call_limit
            )
            if fresh and no_failed_url and within_budget:
                for call in calls:
                    yield ChatEvent(
                        kind="tool",
                        data={
                            "phase": "start",
                            "skill": call.name,
                            "status": "running",
                            "call_id": call.id,
                        },
                    )
                parallel_outcomes = await _execute_parallel_tool_calls(
                    session,
                    resolved_user,
                    conversation,
                    allowed,
                    calls,
                    settings,
                    connections,
                    collector=session.info.get("turn_tool_run_ids"),
                )
        file_failed = False
        file_edit_ok = False
        file_edit_failed = False
        file_edit_limit_blocked = False
        web_limit_blocked = False
        repeat_blocked_round = False
        for call_index, call in enumerate(calls):
            if call_index not in parallel_outcomes:
                yield ChatEvent(
                    kind="tool",
                    data={
                        "phase": "start",
                        "skill": call.name,
                        "status": "running",
                        "call_id": call.id,
                    },
                )
            journal_call_id = await agent_journal.record_call_proposed(
                journal_session,
                run_id=journal_run_id,
                step_id=step_id,
                conversation=conversation,
                branch_id=branch.id if branch is not None else None,
                call_index=call_index,
                provider_call_id=call.id,
                skill_key=call.name,
                arguments=action_arguments(_safe_arguments(call.arguments)),
            )
            await agent_journal.append_event(
                journal_session,
                journal_run_id,
                "tool",
                {
                    "phase": "start",
                    "skill": call.name,
                    "status": "running",
                    "call_id": call.id,
                },
            )
            file_skill_limit_blocked = False
            repeat_blocked = False
            served_from_cache = False
            call_signature = _tool_call_signature(call)
            call_urls = _urls_from_tool_call(call)
            if call_index in parallel_outcomes:
                outcome = parallel_outcomes[call_index]
                tool_calls_executed += 1
                if call.name in _WEB_TOOL_SKILLS:
                    web_tool_calls += 1
            elif call.name in {"fetch_url", "browser_read"} and any(
                url in failed_urls for url in call_urls
            ):
                repeat_blocked = True
                repeat_blocked_round = True
                failed_url = next(url for url in call_urls if url in failed_urls)
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        f"URL уже не загрузился в этом ходе: {failed_url} "
                        f"({failed_urls[failed_url]}). Не повторяй его — используй другой "
                        "источник или уже полученные данные."
                    ),
                    summary="повторный недоступный URL",
                )
            elif call_signature in failed_tool_signatures:
                repeat_blocked = True
                repeat_blocked_round = True
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        "Этот вызов уже завершился ошибкой в этом ходе "
                        f"({failed_tool_signatures[call_signature]}). Не повторяй его с "
                        "теми же аргументами — измени аргументы/источник или используй "
                        "уже полученные данные."
                    ),
                    summary="повторный вызов после ошибки",
                )
            elif call.name in _CACHEABLE_READ_SKILLS and call_signature in result_cache:
                served_from_cache = True
                cached = result_cache[call_signature]
                outcome = ToolOutcome(
                    status="ok",
                    content=cached.content,
                    summary=f"{cached.summary} (из кэша этого хода)",
                    attachment_ids=cached.attachment_ids,
                    detail=cached.detail,
                )
            elif call.name in _WEB_TOOL_SKILLS and web_tool_calls >= web_call_limit:
                web_limit_blocked = True
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        f"Лимит веб-вызовов на этот ход исчерпан "
                        f"({web_call_limit}). Не вызывай fetch_url, web_search, "
                        "browser_read или research снова: опирайся на уже полученные данные, "
                        "при необходимости вызови create_chart или render_svg и дай ответ."
                    ),
                    summary="лимит веб-вызовов",
                )
            elif (
                call.name in _REPEAT_LIMITED_FILE_SKILLS
                and file_skill_attempts.get(call.name, 0) >= _FILE_SKILL_ATTEMPT_LIMIT
            ):
                file_skill_limit_blocked = True
                if call.name in _EDIT_FILE_SKILLS:
                    file_edit_limit_blocked = True
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        f"Слишком много попыток вызова {call.name} "
                        f"({_FILE_SKILL_ATTEMPT_LIMIT}) в одном ходе. Не вызывай его снова: "
                        "если файл уже создан — дай короткий финальный ответ; если нет — "
                        "назови причину ошибки и попроси уточнить запрос."
                    ),
                    summary="лимит попыток файлового инструмента",
                )
            elif (
                call.name in _REPEAT_LIMITED_FILE_SKILLS
                and file_skill_successes.get(call.name, 0) >= _REPEAT_FILE_SKILL_LIMIT
            ):
                # The model sometimes keeps "improving" an already created/edited
                # file with many spreadsheet_edit/create_* calls instead of
                # answering. After two successful calls in one turn, ask for the
                # final answer and refuse further file-producing calls.
                file_skill_limit_blocked = True
                if call.name in _EDIT_FILE_SKILLS:
                    file_edit_limit_blocked = True
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        f"Файл уже сохранён и прикреплён к ответу (успешных вызовов "
                        f"{call.name}: {_REPEAT_FILE_SKILL_LIMIT}). Не вызывай "
                        f"{call.name} и send_file снова в этом ходе; дай короткий "
                        "финальный ответ (1–3 предложения), назвав сохранённый файл."
                    ),
                    summary="лимит повторных вызовов файла",
                )
            elif tool_calls_executed >= max_tool_calls:
                budget_exhausted = True
                outcome = ToolOutcome(
                    status="error",
                    content=(
                        f"Лимит вызовов инструментов на этот ход исчерпан "
                        f"({max_tool_calls}); действие не выполнено."
                    ),
                    summary="лимит бюджета",
                )
            else:
                tool_calls_executed += 1
                if call.name in _WEB_TOOL_SKILLS:
                    web_tool_calls += 1
                if call.name in _REPEAT_LIMITED_FILE_SKILLS:
                    file_skill_attempts[call.name] = file_skill_attempts.get(call.name, 0) + 1
                try:
                    outcome = await _execute_tool_call(
                        session,
                        resolved_user,
                        conversation,
                        allowed,
                        call,
                        settings,
                        connections,
                        journal_session=journal_session,
                        journal_run_id=journal_run_id,
                    )
                except Exception:
                    # Never let one tool crash the whole stream: recover, report an
                    # error tool event, and keep the turn going (yields `done`).
                    logger.exception(
                        "tool execution crashed conversation=%s skill=%s",
                        conversation.id,
                        call.name,
                    )
                    await session.rollback()
                    outcome = ToolOutcome(
                        status="error",
                        content=f"Инструмент {call.name} завершился внутренней ошибкой.",
                        summary="ошибка инструмента",
                    )
            await _journal_call_outcome(
                journal_session,
                journal_call_id,
                outcome,
                settings=settings,
                user_id=owner_id,
            )
            await agent_journal.append_event(
                journal_session,
                journal_run_id,
                "tool",
                {
                    "phase": "done",
                    "skill": call.name,
                    "status": outcome.status,
                    "call_id": call.id,
                    "summary": outcome.summary[:500],
                },
            )
            if outcome.status == "pending" and journal_run_id is not None:
                await agent_journal.set_run_status(
                    journal_session, journal_run_id, "awaiting_confirmation"
                )
            if outcome.status == "pending":
                pending_confirmation = True
            if (
                outcome.status == "error"
                and call.name in _WEB_TOOL_SKILLS
                and "rate limit" in f"{outcome.summary or ''} {outcome.content or ''}".lower()
            ):
                # Firecrawl answered 429 even after a retry: stop offering web
                # tools and finalize from what the searches already collected.
                web_limit_blocked = True
                web_tool_calls = web_call_limit
            if (
                outcome.status == "error"
                and not file_skill_limit_blocked
                and not web_limit_blocked
                and not repeat_blocked
            ):
                failed_tool_signatures[call_signature] = str(outcome.summary or outcome.content)[
                    :240
                ]
                if call.name in {"fetch_url", "browser_read"}:
                    error_text = str(outcome.summary or "ошибка загрузки")[:160]
                    for url in call_urls:
                        failed_urls[url] = error_text
            elif (
                outcome.status == "ok"
                and call.name in _CACHEABLE_READ_SKILLS
                and not served_from_cache
                and outcome.tool_run_id is not None
            ):
                result_cache[call_signature] = ToolOutcome(
                    status="ok",
                    content=outcome.content,
                    summary=outcome.summary,
                    attachment_ids=outcome.attachment_ids,
                    detail=outcome.detail,
                )
            if outcome.status == "ok" and call.name in _REPEAT_LIMITED_FILE_SKILLS:
                file_skill_successes[call.name] = file_skill_successes.get(call.name, 0) + 1
                if call.name in _EDIT_FILE_SKILLS:
                    file_edit_ok = True
            if (
                call.name in _FILE_PRODUCING_SKILLS
                and outcome.status != "ok"
                and not file_skill_limit_blocked
            ):
                file_failed = True
            if (
                call.name in _EDIT_FILE_SKILLS
                and outcome.status != "ok"
                and not file_skill_limit_blocked
            ):
                file_edit_failed = True
            generated_attachment_ids.update(outcome.attachment_ids)
            detail: dict[str, str] = {}
            if outcome.detail:
                detail["detail"] = outcome.detail
            yield ChatEvent(
                kind="tool",
                data={
                    "phase": "done",
                    "skill": call.name,
                    "status": outcome.status,
                    "call_id": call.id,
                    "summary": outcome.summary[:MAX_TOOL_SUMMARY_CHARS],
                    **detail,
                    **(
                        {"pending_tool_id": str(outcome.pending_tool_id)}
                        if outcome.pending_tool_id is not None
                        else {}
                    ),
                    **(
                        {"arguments": outcome.pending_arguments}
                        if outcome.pending_arguments is not None
                        else {}
                    ),
                },
            )
            if outcome.tool_run_id is not None:
                tool_part: dict[str, Any] = {
                    "type": "tool",
                    "tool_run_id": str(outcome.tool_run_id),
                    "skill": call.name,
                    "status": outcome.status,
                    "summary": outcome.summary[:500] if outcome.summary else None,
                }
                if outcome.detail:
                    tool_part["detail"] = outcome.detail
                turn_parts.append(tool_part)
            tool_content = outcome.content
            if call.name != "read_file":
                tool_content = await _offload_tool_content(
                    conversation, settings, call.name, tool_content
                )
            messages.append(
                ProviderMessage(
                    role="tool",
                    content=tool_content,
                    tool_call_id=call.id,
                    name=call.name,
                )
            )
            if pending_confirmation:
                # Stop here: the turn waits for the user's decision. A new turn
                # (enqueued after approval) resumes the remaining steps (Stage 4.3).
                break

        if pending_confirmation:
            break
        if budget_exhausted:
            break

        if overflow_web_calls or web_limit_blocked:
            web_budget_exhausted = True
            web_budget_notified = True
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Лимит веб-вызовов на этот ход исчерпан. Веб-инструменты "
                        "отключены; дай финальный ответ по существу на основе уже "
                        "собранной информации, не вызывая инструменты."
                    ),
                )
            )
            break
        if repeat_blocked_round:
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Не повторяй вызовы и URL, которые уже завершились ошибкой в этом "
                        "ходе. Измени аргументы/источник или используй уже полученные "
                        "данные и дай ответ."
                    ),
                )
            )
        if file_failed:
            # The file skill errored (e.g. SVG sanitizer). Never let the model
            # claim an attachment that does not exist: retry or say it failed.
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Инструмент создания файла завершился ОШИБКОЙ — файл НЕ создан и НЕ "
                        "прикреплён. Не пиши, что он приложен. Исправь аргументы (например, "
                        "убери из SVG комментарии, <style>, <image>, внешние ссылки) и повтори "
                        "вызов; для графика по числам используй create_chart."
                    ),
                )
            )
        elif file_edit_limit_blocked:
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Лимит повторных файловых вызовов в этом ходе достигнут. Больше не "
                        "вызывай инструменты: дай короткий финальный ответ (1–3 предложения) "
                        "и назови сохранённый файл."
                    ),
                )
            )
        elif file_edit_ok:
            edit_at_limit = any(
                file_skill_successes.get(skill, 0) >= _REPEAT_FILE_SKILL_LIMIT
                for skill in _EDIT_FILE_SKILLS
            )
            if edit_at_limit:
                edit_nudge = (
                    "Файл сохранён и прикреплён к ответу; правок больше не нужно. Не "
                    "вызывай инструменты снова: дай короткий финальный ответ "
                    "(1–3 предложения) и назови сохранённый файл."
                )
            else:
                edit_nudge = (
                    "Файл сохранён и прикреплён к ответу; send_file не нужен. Если из "
                    "условия остались незаданные операции (ячейки, формулы, стили, "
                    "ширина, листы) — выполни ровно ОДИН финальный вызов со всеми "
                    "оставшимися операциями сразу; иначе дай короткий финальный ответ "
                    "(1–3 предложения), назвав сохранённый файл."
                )
            messages.append(ProviderMessage(role="system", content=edit_nudge))
        elif file_edit_failed:
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Файловый инструмент завершился ошибкой — файл не изменён. Исправь "
                        "аргументы по тексту ошибки и повтори вызов; после успеха не делай "
                        "лишних правок, а дай короткий финальный ответ."
                    ),
                )
            )
        elif any(call.name in _FILE_PRODUCING_SKILLS for call in calls):
            # A saved artifact is the result. Without this nudge reasoning models
            # often start "let me draw a simpler version" and burn the whole
            # output budget on another pass, leaving no final answer.
            messages.append(
                ProviderMessage(
                    role="system",
                    content=(
                        "Файл уже сохранён и прикреплён к ответу. Не создавай его повторно "
                        "и не рисуй упрощённые версии. Дай содержательный финальный ответ "
                        "по сути (ключевые этапы, решения и выводы схемы или документа — "
                        "3–6 предложений, не только ссылку на файл) и назови сохранённый файл."
                    ),
                )
            )

    # Tool-round or per-turn budget can run out while the model is still
    # investigating (BR-0028..31, BR-0033/0034). Give it one final tool-free
    # completion to answer from what it already has instead of ending silently
    # with only an interim progress note or the misleading "reasoning hit the
    # output limit" error. Interim step reports stay in the same message.
    if (
        not final_answer_complete
        and not pending_confirmation
        and not repetition_aborted
        and (rounds_exhausted or truncated or budget_exhausted or web_budget_exhausted)
    ):
        if web_budget_exhausted:
            final_hint = (
                "Лимит веб-вызовов на этот ход исчерпан. Не вызывай инструменты. "
                "Дай пользователю финальный ответ по существу на основе уже собранной "
                "информации; если данных не хватает — честно скажи, чего именно не хватает."
            )
        elif budget_exhausted:
            final_hint = (
                "Лимит шагов или бюджета этого ответа исчерпан. Не вызывай инструменты. "
                "Дай пользователю финальный ответ по существу на основе уже собранной "
                "информации; если данных не хватает — честно скажи, чего именно не хватает."
            )
        else:
            final_hint = (
                "Лимит шагов с инструментами исчерпан. Не вызывай инструменты. "
                "Дай пользователю финальный ответ по существу на основе уже собранной "
                "информации; если данных не хватает — честно скажи, чего именно."
            )
        final_messages = [
            *messages,
            ProviderMessage(role="system", content=final_hint),
        ]
        try:
            final_result = await provider.complete(final_messages, active_model)
        except Exception as exc:  # noqa: BLE001 - final answer is best-effort
            logger.warning(
                "final answer after exhausted rounds failed conversation=%s: %s",
                conversation.id,
                exc,
            )
        else:
            input_tokens += int(final_result.input_tokens or 0)
            output_tokens += int(final_result.output_tokens or 0)
            cost_rub += float(final_result.cost_rub or 0.0)
            final_answer = str(final_result.text or "").strip()
            if final_answer and _looks_like_raw_tool_markup(final_answer):
                final_answer = _strip_raw_tool_markup(final_answer)
            if final_answer:
                if not meta_emitted:
                    meta_emitted = True
                    yield ChatEvent(kind="meta", data=dict(meta_data))
                separator = "\n\n" if final_text else ""
                yield ChatEvent(kind="delta", data={"text": separator + final_answer})
                final_parts.append(separator + final_answer)
                _record_text_segment(final_answer)
                final_text = "".join(final_parts).strip()
                final_answer_complete = True
                truncated = False
                rounds_exhausted = False
                budget_exhausted = False
                web_budget_exhausted = False

    if final_text and _looks_like_raw_tool_markup(final_text):
        final_text = _strip_raw_tool_markup(final_text)
        tool_parts = [part for part in turn_parts if part.get("type") == "tool"]
        turn_parts = (
            [*tool_parts, {"type": "text", "text": final_text}] if final_text else tool_parts
        )
        if not final_text:
            final_answer_complete = False
        else:
            if not meta_emitted:
                meta_emitted = True
                yield ChatEvent(kind="meta", data=dict(meta_data))
            yield ChatEvent(kind="replace", data={"text": final_text})

    # Never end a turn silently with only an interim progress note: if the
    # final tool-free answer above failed/was empty, tell the user explicitly
    # how to continue instead of leaving the last progress sentence as answer.
    if (
        not final_answer_complete
        and final_text
        and not pending_confirmation
        and (
            budget_exhausted
            or web_budget_exhausted
            or rounds_exhausted
            or truncated
            or repetition_aborted
        )
    ):
        if web_budget_exhausted:
            notice_reason = "достигнут лимит веб-вызовов этого ответа"
        elif budget_exhausted:
            notice_reason = "достигнут лимит бюджета этого ответа"
        elif repetition_aborted:
            notice_reason = "модель начала повторяться"
        elif truncated:
            notice_reason = "размышление модели упёрлось в лимит вывода"
        else:
            notice_reason = "достигнут лимит шагов с инструментами"
        notice = (
            f"\n\n⚠️ Ответ не завершён: {notice_reason}. "
            "Напишите «продолжи», чтобы я продолжил с этого места."
        )
        final_text = f"{final_text.rstrip()}{notice}"
        if turn_parts and turn_parts[-1].get("type") == "text":
            turn_parts[-1]["text"] = str(turn_parts[-1].get("text") or "").rstrip() + notice
        else:
            turn_parts.append({"type": "text", "text": notice.strip()})
        yield ChatEvent(kind="delta", data={"text": notice})

    # If reasoning swallowed the whole output budget but a file was produced,
    # still deliver the result instead of a "truncated" error: the artifact is
    # what the user asked for. Name the saved files.
    if not final_text and generated_attachment_ids:
        from app.models.attachment import ConversationAttachment as _Att
        from app.models.workspace import WorkspaceFile as _WF

        file_ids = (
            await session.scalars(select(_Att.file_id).where(_Att.id.in_(generated_attachment_ids)))
        ).all()
        names = (
            (await session.scalars(select(_WF.name).where(_WF.id.in_(file_ids)))).all()
            if file_ids
            else []
        )
        saved = [name for name in names if name]
        if saved:
            final_text = SAVED_FILES_PREFIX + ", ".join(saved)
            _record_text_segment(final_text)
            if not meta_emitted:
                meta_emitted = True
                yield ChatEvent(kind="meta", data=dict(meta_data))
            yield ChatEvent(kind="replace", data={"text": final_text})

    if not final_text and pending_confirmation:
        final_text = PENDING_CONFIRMATION_TEXT
        if not turn_parts:
            _record_text_segment(final_text)

    if not final_text:
        if web_budget_exhausted:
            code = "web_budget_exhausted"
            message = (
                "Достигнут лимит веб-вызовов на этот ответ, финальный ответ не "
                "сформирован. Напишите «продолжи», чтобы я продолжил с этого места."
            )
        elif budget_exhausted:
            code = "budget_exhausted"
            message = (
                "Достигнут лимит бюджета на этот ответ. Уточните задачу или разбейте её "
                "на несколько сообщений."
            )
        elif repetition_aborted:
            code = "degenerate_repetition"
            message = (
                "Ответ прерван: модель зациклилась и начала повторяться. "
                "Повторите вопрос или переформулируйте его."
            )
        elif truncated:
            code = "truncated"
            message = (
                "Ответ прерван: размышление модели упёрлось в лимит вывода, "
                "финальный ответ не сформирован. Сократите вопрос или повторите позже."
            )
        elif rounds_exhausted:
            code = "tool_rounds_exhausted"
            message = (
                "Достигнут лимит шагов выполнения инструментов, финальный ответ не "
                "сформирован. Напишите «продолжи», чтобы я продолжил с этого места."
            )
        else:
            code = "empty_response"
            message = "Модель вернула пустой ответ"
        yield ChatEvent(kind="error", data={"code": code, "message": message})
        await _attach_orphan_note(session, conversation, branch, generated_attachment_ids)
        return

    # Ensure generated files are referenced by name in the reply text so the
    # client's mention-linkifier turns them into clickable links. Models often
    # write "two files above" without naming them; append the missing names.
    if generated_attachment_ids and final_text:
        from app.models.attachment import ConversationAttachment as _Att
        from app.models.workspace import WorkspaceFile as _WF

        file_ids = (
            await session.scalars(select(_Att.file_id).where(_Att.id.in_(generated_attachment_ids)))
        ).all()
        if file_ids:
            names = (await session.scalars(select(_WF.name).where(_WF.id.in_(file_ids)))).all()
            missing = [n for n in names if n and n not in final_text]
            if missing:
                listed = ", ".join(f"`{n}`" for n in missing)
                suffix = f"\n\nФайлы: {listed}"
                final_text = f"{final_text.rstrip()}{suffix}"
                if turn_parts and turn_parts[-1].get("type") == "text":
                    turn_parts[-1]["text"] = str(turn_parts[-1].get("text") or "").rstrip() + suffix
                else:
                    turn_parts.append({"type": "text", "text": f"Файлы: {listed}"})
                if not meta_emitted:
                    meta_emitted = True
                    yield ChatEvent(kind="meta", data=dict(meta_data))
                # Keep the live stream identical to the persisted message: the
                # file names were appended after the last delta.
                yield ChatEvent(kind="replace", data={"text": final_text})

    # Stage 10b: second-pass answer critic. Explicit critic_mode reviews every
    # meaningful non-branch answer; with auto mode (default) complex answers
    # (long/code/multi-tool/research) are reviewed even without the toggle.
    # Failure is fail-open (the original answer is kept).
    stripped_final = final_text.strip()
    user_message = None
    try:
        user_message_uuid = uuid.UUID(prepared.user_message_id)
    except (ValueError, AttributeError, TypeError):
        user_message_uuid = None
    if user_message_uuid is not None:
        user_message = await session.get(Message, user_message_uuid)
    question_text = user_message.content if user_message is not None else ""
    explicit_critique = bool(conversation.critic_mode)
    auto_reason: str | None = None
    if not explicit_critique and settings is not None and settings.answer_critic_auto:
        auto_reason = auto_critique_reason(
            question_text,
            final_text,
            tool_calls=tool_calls_executed,
            research_mode=bool(conversation.research_mode),
            web_tools=web_tool_calls,
            min_chars=settings.answer_critic_auto_min_chars,
        )
    critique_reason = "explicit" if explicit_critique else auto_reason
    should_critique = (
        bool(critique_reason)
        and branch is None
        and bool(stripped_final)
        and stripped_final != PENDING_CONFIRMATION_TEXT
        and not (generated_attachment_ids and stripped_final.startswith(SAVED_FILES_PREFIX))
    )
    if should_critique and user_message is not None:
        critic_model = (settings.critic_model if settings is not None else "") or response_model
        critic_evidence = _collect_critic_evidence(messages)
        try:
            outcome, critic_input, critic_output, critic_cost = await critique_answer(
                provider,
                settings,
                critic_model,
                user_message.content,
                final_text,
                evidence=critic_evidence,
            )
        except Exception:
            logger.warning(
                "answer_critic_failed",
                extra={"conversation_id": str(conversation.id)},
                exc_info=True,
            )
        else:
            input_tokens += critic_input
            output_tokens += critic_output
            cost_rub += critic_cost
            accepted_revision = False
            if outcome is not None and outcome.replaces and outcome.revised_text:
                violations = check_answer_constraints(question_text, outcome.revised_text)
                if not violations and user_message is not None:
                    code_error = await _check_code_asserts(
                        question_text, outcome.revised_text, settings
                    )
                    if code_error:
                        violations.append(code_error)
                if violations:
                    logger.warning(
                        "answer_critic_revision_rejected",
                        extra={
                            "conversation_id": str(conversation.id),
                            "violations": violations,
                        },
                    )
                else:
                    final_text = outcome.revised_text
                    accepted_revision = True
                    tool_parts = [part for part in turn_parts if part.get("type") == "tool"]
                    turn_parts = [*tool_parts, {"type": "text", "text": final_text}]
                    yield ChatEvent(kind="replace", data={"text": final_text})
            logger.info(
                "answer_critic_done",
                extra={
                    "conversation_id": str(conversation.id),
                    "reason": critique_reason,
                    "verdict": outcome.verdict if outcome is not None else "unparsed",
                    "issues": len(outcome.issues) if outcome is not None else 0,
                    "replaced": accepted_revision,
                },
            )

    # Final deterministic gate: no finished answer may ship with an explicit
    # constraint violation if one focused repair call can fix it. Fail-open: the
    # original answer is kept when repair is unavailable or still invalid.
    gate_text = final_text.strip()
    can_repair = (
        branch is None
        and user_message is not None
        and bool(question_text)
        and bool(gate_text)
        and gate_text != PENDING_CONFIRMATION_TEXT
        and not (generated_attachment_ids and gate_text.startswith(SAVED_FILES_PREFIX))
    )
    if can_repair:
        final_violations = check_answer_constraints(question_text, gate_text)
        try:
            from app.services.doc_retrieval import (
                DOC_RETRIEVAL_HEADER,
                verify_retrieval_citations,
            )

            retrieval_msg = next(
                (
                    message.content
                    for message in messages
                    if message.role == "system" and DOC_RETRIEVAL_HEADER in message.content
                ),
                "",
            )
            if retrieval_msg:
                final_violations.extend(verify_retrieval_citations(gate_text, retrieval_msg))
        except Exception:  # noqa: BLE001 - citation verification is best-effort
            logger.warning("doc_citation_verification_failed", exc_info=True)
        if not final_violations:
            code_error = await _check_code_asserts(question_text, gate_text, settings)
            if code_error:
                final_violations.append(code_error)
        if final_violations:
            logger.warning(
                "answer_final_constraints_violated conversation=%s violations=%s",
                conversation.id,
                final_violations,
            )
            try:
                from app.services.answer_refine import repair_answer

                repair = await repair_answer(
                    provider,
                    settings,
                    response_model,
                    question_text,
                    final_text,
                    final_violations,
                )
            except Exception:  # noqa: BLE001 - final repair is fail-open
                logger.warning("answer_repair_failed", exc_info=True)
                repair = None
            if repair is not None:
                input_tokens += repair.input_tokens
                output_tokens += repair.output_tokens
                cost_rub += repair.cost_rub
                if repair.changed:
                    final_text = repair.content
                    tool_parts = [part for part in turn_parts if part.get("type") == "tool"]
                    turn_parts = [*tool_parts, {"type": "text", "text": final_text}]
                    yield ChatEvent(kind="replace", data={"text": final_text})
                    logger.info(
                        "answer_constraints_repaired conversation=%s",
                        conversation.id,
                    )

    last_sequence = (
        await session.scalar(
            select(func.max(Message.sequence)).where(
                Message.conversation_id == conversation.id,
                *(
                    [Message.branch_id == branch.id]
                    if branch is not None
                    else [Message.branch_id.is_(None)]
                ),
            )
        )
        or 0
    )
    assistant = Message(
        conversation_id=conversation.id,
        sequence=last_sequence + 1,
        role=MessageRole.assistant,
        content=final_text,
        parts=turn_parts or None,
        model=response_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_rub=cost_rub,
        branch_id=branch.id if branch is not None else None,
    )
    conversation.updated_at = datetime.now(UTC)
    session.add(assistant)
    # Cumulative counters survive a later chat deletion (overall statistics).
    # With the journal on, a run records usage exactly once, so a retry cannot
    # double count (Stage 2.2).
    # Without a journal there is no run row to own the usage; accrue here as
    # before. With the journal, finish_run records it exactly once, atomically
    # with the run totals (Stage 2.2 review).
    if journal_session is None or journal_run_id is None:
        accrue_user_totals(resolved_user, input_tokens, output_tokens, cost_rub)
    await session.commit()
    await session.refresh(assistant)
    # Persist the turn's tool steps as parts of the assistant message so the
    # step timeline is restored on reload, like OpenCode message parts.
    from app.models.tool_run import ToolRun

    turn_run_ids = session.info.pop("turn_tool_run_ids", None)
    if isinstance(turn_run_ids, list) and turn_run_ids:
        await session.execute(
            update(ToolRun).where(ToolRun.id.in_(turn_run_ids)).values(message_id=assistant.id)
        )
        await session.commit()
    # Step 0.35.0 binding: files a skill generated during the reply belong to
    # the assistant message, not to the composer. Runs after the message commit
    # so the target id exists; idempotent and conversation-scoped.
    await _bind_generated_attachments(session, conversation, generated_attachment_ids, assistant.id)

    done_data: dict[str, Any] = {
        "message_id": str(assistant.id),
        "model": response_model,
        "title": conversation.title,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_rub": cost_rub,
        },
    }
    if branch is not None:
        done_data["branch_id"] = str(branch.id)
    yield ChatEvent(
        kind="done",
        data=done_data,
    )


async def _journal_call_outcome(
    session: AsyncSession | None,
    call_row_id: uuid.UUID | None,
    outcome: ToolOutcome,
    *,
    settings: Settings | None,
    user_id: uuid.UUID,
) -> None:
    """Mirror a tool outcome into the journal; a no-op without a journal row."""
    if call_row_id is None or session is None:
        return
    if outcome.status == "pending":
        await agent_journal.mark_call_pending(session, call_row_id, outcome.pending_tool_id)
        return
    if outcome.status == "ok":
        await agent_journal.record_call_result(
            session,
            call_row_id,
            settings=settings,
            user_id=user_id,
            status="ok",
            result=outcome.content,
            detail=outcome.detail,
        )
        return
    if outcome.status == "error":
        await agent_journal.record_call_result(
            session,
            call_row_id,
            settings=settings,
            user_id=user_id,
            status="error",
            error=outcome.content,
            detail=outcome.detail,
        )
        return
    await agent_journal.record_call_result(
        session,
        call_row_id,
        settings=settings,
        user_id=user_id,
        status=outcome.status,
        result=outcome.content,
        detail=outcome.detail,
    )


async def stream_reply(
    session: AsyncSession,
    provider: ChatProvider,
    conversation: Conversation,
    prepared: PreparedChat,
    user: User | None = None,
    branch: ConversationBranch | None = None,
    settings: Settings | None = None,
    database: Any = None,
    connections: dict[str, set] | None = None,
) -> AsyncIterator[ChatEvent]:
    """Public entry point: run one turn and keep the execution journal honest.

    When the journal is off this is a thin pass-through. When it is on, a run
    row is created before any work and finished as ``done``/``failed``/``unknown``
    afterwards, so a disconnect or crash never looks like success.
    """
    if not agent_journal.enabled(settings):
        async for event in _stream_reply_impl(
            session,
            provider,
            conversation,
            prepared,
            user,
            branch,
            settings,
            database,
            connections,
        ):
            yield event
        return

    resolved_user = user or await session.get(User, conversation.user_id)
    kind = (
        "branch"
        if branch is not None
        else ("flow" if conversation.mode == CONVERSATION_MODE_FLOW else "chat")
    )
    journal_factory = _journal_session_factory(session, database)
    if journal_factory is None:
        # No independent session is available (a direct caller without a
        # Database and without a bound engine): run without the journal rather
        # than fail the reply.
        logger.warning("agent journal skipped: no session factory available")
        async for event in _stream_reply_impl(
            session,
            provider,
            conversation,
            prepared,
            user,
            branch,
            settings,
            database,
            connections,
        ):
            yield event
        return
    completed = False
    failed = False
    done_data: dict[str, Any] = {}
    async with journal_factory() as journal_session:
        run_id = await agent_journal.start_run(
            journal_session,
            conversation,
            user=resolved_user,
            kind=kind,
            model=prepared.model,
            branch_id=branch.id if branch is not None else None,
            input_message_id=prepared.user_message_id,
        )
        try:
            async for event in _stream_reply_impl(
                session,
                provider,
                conversation,
                prepared,
                user,
                branch,
                settings,
                database,
                connections,
                journal_run_id=run_id,
                journal_session=journal_session,
            ):
                if event.kind == "done":
                    completed = True
                    done_data = event.data or {}
                elif event.kind == "error":
                    failed = True
                yield event
        finally:
            if run_id is not None:
                usage = done_data.get("usage") or {}
                status = "done" if completed else ("failed" if failed else "unknown")
                current = await agent_journal.get_run_status(journal_session, run_id)
                if current in ("awaiting_confirmation", "awaiting_input"):
                    # The turn stopped at a confirmation; the run waits for the
                    # user's decision instead of finishing (Stage 4.3).
                    status = current
                message_id = done_data.get("message_id")
                try:
                    await agent_journal.finish_run(
                        journal_session,
                        run_id,
                        status=status,
                        input_tokens=int(usage.get("input_tokens") or 0),
                        output_tokens=int(usage.get("output_tokens") or 0),
                        cost_rub=float(usage.get("cost_rub") or 0.0),
                        assistant_message_id=uuid.UUID(message_id) if message_id else None,
                        error=(
                            None
                            if status == "done"
                            else (
                                "провайдер или выполнение завершились ошибкой"
                                if status == "failed"
                                else agent_journal.UNKNOWN_RUN_RESULT
                            )
                        ),
                    )
                except Exception:  # pragma: no cover - journal must not break the stream
                    logger.exception("agent journal finish_run failed run=%s", run_id)
                try:
                    await agent_journal.append_event(
                        journal_session,
                        run_id,
                        status,
                        {
                            "status": status,
                            "message_id": done_data.get("message_id"),
                            "usage": done_data.get("usage") or {},
                        },
                    )
                except Exception:  # pragma: no cover - journal must not break the stream
                    logger.exception("agent journal append terminal event failed run=%s", run_id)


def _journal_session_factory(session: AsyncSession, database: Any):
    """A session factory for journal writes, independent of the request session.

    ``database`` is the app Database on the normal path. Direct ``stream_reply``
    callers may not pass it, so fall back to the request session's own bind.
    """
    if database is not None:
        return database.session_factory
    bind = session.bind
    if bind is None:
        return None
    from sqlalchemy.ext.asyncio import async_sessionmaker

    return async_sessionmaker(bind=bind, expire_on_commit=False)


# Skill keys for managing the current chat (Step 2.2 §2.1). They are always
# offered on every chat (standard, project and flow), in addition to the role's
# skills, so the assistant can rename or reconfigure the chat it is in.
CHAT_MANAGEMENT_SKILL_KEYS: tuple[str, ...] = (
    "get_chat_settings",
    "rename_chat",
    "set_chat_preset",
    "set_chat_model",
    "set_chat_pinned",
    "set_chat_archived",
    "list_presets",
    "list_skills",
    "list_models",
    "doc_generate",
    "generate_image",
    "create_diagram",
    "create_chart",
    "render_svg",
    "create_drawio",
    "webapp_generate",
    "server_setup",
    "ssh_list",
    "ssh_run",
    "ssh_write_file",
    "ssh_daemon",
    "send_file",
    # File/folder management within the chat's own scope (project chats use the
    # project; projectless chats use the hidden "Вложения" project). Offered in
    # every chat so any role can organise files, not just curator/documentalist
    # (mutation skills stay confirm-gated).
    "list_files",
    "find_files",
    "search_files",
    "search_documents",
    "read_lines",
    "read_file",
    "edit_file",
    # Spreadsheet viewer/editor skills (Step 3.5.1 T2): reading is safe, editing
    # is confirm-gated and always writes a new .xlsx attachment.
    "spreadsheet_read",
    "spreadsheet_edit",
    # Documents (2.2.1 doc_read/doc_edit): structured DOCX/PDF reading (safe)
    # and copy-editing with confirmation (doc_edit always stores a new file).
    "doc_read",
    "doc_edit",
    "create_folder",
    "move_file",
    "read_chat_file",
    "delete_file",
    # Step 2.3.1 (direction B): assistant-side user preset / skill customisation.
    # Read-only skills run; mutation skills are confirm (refused until a user
    # confirm step applies them through the user-preset APIs).
    "list_user_presets",
    "get_user_preset",
    "create_user_preset",
    "update_user_preset",
    "add_user_role",
    "set_role_skills",
    "set_preset_overrides",
    "apply_preset_to_chat",
    # Orchestration: the model can decide from context to run a task through a
    # role chain (confirm-gated; quota-spending; writes the task+result to chat).
    "run_role_chain",
    # Project management from chat: the model can see real projects, create one,
    # and move the current chat. Moving is reversible/prevalidated and safe;
    # creating still asks for confirmation.
    "list_projects",
    "create_project",
    "move_chat_to_project",
)


def _resolve_skills(
    conversation: Conversation,
    settings: Settings | None = None,
) -> tuple[Skill, ...]:
    try:
        role_skills = skills_for_agent(conversation.agent_key)
    except RuntimeError:
        logger.exception(
            "agent %s has an invalid skill reference; continuing without role tools",
            conversation.agent_key,
        )
        role_skills = ()
    catalog = {skill.key: skill for skill in load_skills()}
    always = [catalog[key] for key in CHAT_MANAGEMENT_SKILL_KEYS if key in catalog]
    # Every chat gets the Focus Chain plan tool (OpenCode todo), an isolated
    # subagent tool, progressive-disclosure skill resources and the UI
    # interaction checklist, even when the role does not list them explicitly.
    for key in (
        "update_plan",
        "run_subagent",
        "read_skill_resource",
        "ui_interaction_design",
    ):
        if key in catalog:
            always.append(catalog[key])
    # Web search (and the multi-query research skill) is offered in every chat
    # (including Flow) once configured. It is billed per request by Yandex Cloud,
    # so it only appears when ready.
    if settings is not None and settings.web_search_ready:
        # fetch_url is the cheap/fast path for known URLs (official docs, etc.);
        # browser_read stays for JS-heavy pages and research/web_search for open
        # queries. Expose all four together so the model does not fall back to
        # the slower browser or fail without a way to read a named site.
        for key in ("web_search", "research", "fetch_url"):
            if key in catalog:
                always.append(catalog[key])
    # Read-only Playwright page rendering (stage 11): offered in every chat
    # only when the isolated browser service is configured.
    if settings is not None and settings.browser_ready and "browser_read" in catalog:
        always.append(catalog["browser_read"])
    resolved = role_skills + tuple(always)
    if settings is not None:
        resolved = filter_skills_by_tier(resolved, settings.allowed_skill_tiers)
    # One ToolSpec per key: a role skill that is also always-available must not
    # produce a duplicate provider tool (Stage 6.2).
    seen: set[str] = set()
    unique: list[Skill] = []
    for skill in resolved:
        if skill.key in seen:
            continue
        seen.add(skill.key)
        unique.append(skill)
    return tuple(unique)


def _tool_specs(skills: Sequence[Skill]) -> tuple[ToolSpec, ...]:
    return tuple(
        ToolSpec(
            name=skill.key,
            description=skill.description,
            parameters=skill.input_schema,
        )
        for skill in skills
    )


# --- provider tool scoping (performance) --------------------------------------
#
# A plain chat resolves ~54 tools (~50k chars of schemas = ~12.5k tokens) even
# for a one-line question. We keep all of them executable server-side but send
# the model only the core set plus groups triggered by the recent user messages
# (or role skills, which are always included). Descriptions/schema texts are
# shortened for the provider only; the catalog keeps full text for the admin UI.
_PROVIDER_CORE_SKILLS = frozenset(
    {
        "get_chat_settings",
        "read_skill_resource",
        "list_files",
        "send_file",
        "search_history",
        # Charts and sandbox/tool-output reads are needed in every chat (plain
        # chats have no role skills, yet large fetch_url results are offloaded
        # to tool-output/... and read with read_file; "построй график" needs
        # create_chart instead of returning a matplotlib snippet).
        "create_chart",
        "read_file",
    }
)

# Deep-research tools stay executable server-side, but are not offered in an
# ordinary chat: plain informational questions use web_search + fetch_url, like
# OpenCode. Explicit research mode and roles that list these skills still get
# them.
_PROVIDER_DEEP_WEB_SKILLS = frozenset({"research", "browser_read"})
_SUBAGENT_INTENT_RE = re.compile(r"(?iu)(?:субагент|суб-агент|оркестр|role_chain|делегир)")

_PROVIDER_TOOL_GROUPS: dict[str, frozenset[str]] = {
    "files": frozenset(
        {
            "find_files",
            "search_files",
            "search_documents",
            "read_lines",
            "edit_file",
            "create_folder",
            "move_file",
            "read_chat_file",
            "delete_file",
            "read_file",
            "write_file",
            "run_python",
        }
    ),
    "office": frozenset(
        {
            "doc_generate",
            "doc_edit",
            "doc_read",
            "spreadsheet_read",
            "spreadsheet_edit",
        }
    ),
    "web": frozenset({"web_search", "fetch_url"}),
    "ssh": frozenset({"ssh_list", "ssh_run", "ssh_write_file", "ssh_daemon", "server_setup"}),
    "presets": frozenset(
        {
            "list_user_presets",
            "get_user_preset",
            "create_user_preset",
            "update_user_preset",
            "add_user_role",
            "set_role_skills",
            "set_preset_overrides",
            "apply_preset_to_chat",
            "run_role_chain",
        }
    ),
    "chat_admin": frozenset(
        {
            "get_chat_settings",
            "rename_chat",
            "set_chat_preset",
            "set_chat_model",
            "set_chat_pinned",
            "set_chat_archived",
            "list_presets",
            "list_skills",
            "list_models",
            "list_projects",
            "list_project_chats",
            "create_project",
            "move_chat_to_project",
        }
    ),
    "diagrams": frozenset(
        {
            "generate_image",
            "create_diagram",
            "create_chart",
            "render_svg",
            "create_drawio",
            "webapp_generate",
            "ui_interaction_design",
        }
    ),
}

_PROVIDER_GROUP_PATTERNS: dict[str, re.Pattern[str]] = {
    "files": re.compile(
        r"(?iu)(?:\b(?:файл\w*|папк\w*|вложени\w*|прикреп\w*|скача\w*|скачат\w*|загруз\w*|"
        r"сохран\w*|переимен\w*|перенес\w*|удал\w*|прочита\w*|прочти\w*|код\w*|python|"
        r"скрипт\w*|программ\w*|функци\w*|запуст\w*|выполн\w*|тест\w*|assert|regex|"
        r"регулярк\w*|csv|txt|md)\b|```)"
    ),
    "office": re.compile(
        r"(?iu)(?:excel|xlsx|docx|doc_edit|doc_read|\bpdf\b|\bword\b|ворд|презентац\w*|"
        r"pptx|ячейк\w*|формул\w*|книг[аиуе]\b|столбец\w*|документ\w*|отч[её]т\w*|"
        r"\bфайл\w*|создай.*файл|сгенерируй.*файл|markdown|html)"
    ),
    "web": re.compile(
        r"(?iu)(?:web|интернет\w*|поиск\w*|найд[ииу]\w*|найти|источник\w*|ссылк\w*|"
        r"https?://|www\.|официальн\w*|сайт\w*|актуальн\w*|новост\w*|исслед\w*|"
        r"стать[яию]\w*|страниц\w*|[a-z0-9-]+\.(?:ru|org|com|net|io|gov)|"
        r"како[йаяоеи]\w*[\s\S]{0,60}(?:модул|агент|инструмент|сервис|библиотек|"
        r"модел|подход|вариант|чип|плат|прошивк|решени|движок|ядр|компан|технолог)|"
        r"подойд\w*|подход\w*|справит\w*|сравн\w*|лучше|выбра\w*|подбер\w*|"
        r"подобр\w*|подборк\w*|подбор\b|аналог\w*|вендор\w*|миров\w*|"
        r"альтернатив\w*|замен\w*|менять|сменить|имеет ли смысл|обзор\w*|"
        r"характеристик\w*|цен[аыу]\b|стоимост\w*|рынок|верси\w*|обновлен\w*|"
        r"налог\w*|вычет\w*|закон\w*|лиценз\w*|сертификац\w*|пошлин\w*|ставк\w*)"
    ),
    "ssh": re.compile(
        r"(?iu)(?:ssh|сервер\w*|vps|nginx|docker|systemd|депло\w*|разверн\w*|"
        r"хостинг\w*|логи\b|бэкап\w*|backup)"
    ),
    "presets": re.compile(
        r"(?iu)(?:пресет\w*|preset\w*|\bрол[иья]\b|\bролей\b|скилл\w*|навык\w*|skill\w*|"
        r"шаблон\w*|оркестр\w*|цепочк\w*|субагент\w*)"
    ),
    "chat_admin": re.compile(
        r"(?iu)(?:переимен\w*|название чата|закреп\w*|архив\w*|смени.*модел\w*|"
        r"выбери.*модел\w*|какая модель|какие модели|настройк.*чат\w*|"
        r"настройк.*проект\w*|создай проект\w*|перенес.*чат\w*|список чатов|"
        r"мои проект\w*|найди.*истори\w*|поиск.*истори\w*|история.*чат\w*)"
    ),
    "diagrams": re.compile(
        r"(?iu)(?:картинк\w*|изображен\w*|нарисуй|схем\w*|диаграм\w*|drawio|svg|"
        r"\bграфик\w*|chart\w*|веб-прилож\w*|webapp|лендинг\w*|сайт\w*|презентац\w*|"
        r"интерфейс\w*|\bui\b|\bux\b)"
    ),
}

# Focus Chain is offered only for actionable multi-step work; informational
# questions ("какие есть системы", "подбери обзор") should not get a step plan.
_PLAN_ACTION_RE = re.compile(
    r"(?iu)(?:\b(?:сдела\w*|созда\w*|постро\w*|собер\w*|состав\w*|разработа\w*|"
    r"напиши\w*|написать|исправ\w*|почин\w*|реализу\w*|добав\w*|удал\w*|"
    r"переимен\w*|перенес\w*|настро\w*|запуст\w*|провер\w*|протестир\w*|"
    r"разверн\w*|оптимизир\w*|проанализир\w*|исследу\w*|подготов\w*|"
    r"сгенерир\w*|посчита\w*|рассчита\w*|вычисл\w*|перепровер\w*|"
    r"выведи|вывести|спроектир\w*|"
    r"build|create|make|write|implement|refactor|fix|design|analy[sz]e|"
    r"calculate|compute|generate|prepare|deploy|debug|edit|update)\b|```)"
)

_TOOL_DESC_LIMIT = 240
_TOOL_PARAM_DESC_LIMIT = 110


def _compact_text(text: str, limit: int) -> str:
    """Shorten a tool/schema description for the provider payload."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit]
    best = max((cut.rfind(sep) for sep in (". ", "! ", "? ")), default=-1)
    if best >= 60:
        return cut[: best + 1].strip()
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "…"


def _compact_schema(value: Any) -> Any:
    """Recursively cap verbose parameter descriptions in a tool JSON schema."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key == "description" and isinstance(item, str):
                result[key] = _compact_text(item, _TOOL_PARAM_DESC_LIMIT)
            else:
                result[key] = _compact_schema(item)
        return result
    if isinstance(value, list):
        return [_compact_schema(item) for item in value]
    return value


def _provider_tool_specs(skills: Sequence[Skill]) -> tuple[ToolSpec, ...]:
    """Provider-facing tool specs with compact descriptions (full text stays in catalog)."""
    return tuple(
        ToolSpec(
            name=skill.key,
            description=_compact_text(skill.description, _TOOL_DESC_LIMIT),
            parameters=_compact_schema(skill.input_schema),
        )
        for skill in skills
    )


def select_provider_skills(
    skills: Sequence[Skill],
    conversation: Conversation,
    context: Sequence[ProviderMessage],
    settings: Settings | None = None,
) -> tuple[Skill, ...]:
    """Choose which resolved tools to send to the model on this turn.

    Role skills and the small core set are always included; chat-management
    groups are added only when the latest user messages (or attachments /
    research mode) mention them. Unclassified skills are kept.
    """
    try:
        role_keys = {skill.key for skill in skills_for_agent(conversation.agent_key)}
    except RuntimeError:
        role_keys = set()
    user_messages = [message.content for message in context if message.role == "user"][-3:]
    attachment_context = any(
        message.role == "system"
        and (
            "Файлы проекта:" in message.content
            or "Файлы чата" in message.content
            or "Вложения" in message.content
        )
        for message in context
    )
    haystack = "\n".join(user_messages)
    active_groups: set[str] = set()
    # Like OpenCode, web tools are always offered when web search is ready:
    # a keyword regex misses ordinary factual questions (including non-Russian
    # ones), leaving the model without search and forcing guesses.
    if conversation.research_mode or settings is None or settings.web_search_ready:
        active_groups.add("web")
    if attachment_context:
        active_groups.update({"files", "office"})
    for group, pattern in _PROVIDER_GROUP_PATTERNS.items():
        if pattern.search(haystack):
            active_groups.add(group)
    active_skill_keys: set[str] = set(_PROVIDER_CORE_SKILLS) | set(role_keys)
    for group in active_groups:
        active_skill_keys.update(_PROVIDER_TOOL_GROUPS.get(group, frozenset()))
    if conversation.research_mode:
        active_skill_keys.update(_PROVIDER_DEEP_WEB_SKILLS)
    if _SUBAGENT_INTENT_RE.search(haystack):
        active_skill_keys.add("run_subagent")
    if (
        conversation.plan_mode
        or conversation.research_mode
        or conversation.plan
        or _PLAN_ACTION_RE.search(haystack)
    ):
        active_skill_keys.add("update_plan")
    classified = (
        _PROVIDER_CORE_SKILLS.union(*_PROVIDER_TOOL_GROUPS.values())
        | _PROVIDER_DEEP_WEB_SKILLS
        | {"update_plan", "run_subagent"}
    )
    return tuple(
        skill for skill in skills if skill.key in active_skill_keys or skill.key not in classified
    )


async def _user_skill_overlays(
    session: AsyncSession,
    user: User | None,
    agent_key: str | None,
) -> list[str]:
    """The enabled user skills bound to this chat's agent as system blocks (S2).

    Each block carries the user's own ``instruction_body`` prefixed with the
    skill name. Empty when nothing binds; the base prompt is never included.
    """
    if user is None:
        return []
    from app.services.user_skills import list_user_skills_for_agent

    skills = await list_user_skills_for_agent(session, user.id, agent_key)
    blocks: list[str] = []
    for skill in skills:
        body = (skill.instruction_body or "").strip()
        if not body:
            continue
        name = (skill.name or skill.key).strip()
        block = f"[Пользовательский скилл: {name}]\n{body}"
        resources = skill.resources if isinstance(skill.resources, dict) else {}
        if resources:
            lines = [
                f"- {path} ({len(content)} симв.)"
                for path, content in sorted(resources.items())
                if isinstance(content, str)
            ]
            if lines:
                block += (
                    f"\n\nКлюч навыка для read_skill_resource: {skill.key}\n"
                    "Доступные ресурсы навыка (читай по необходимости через "
                    "read_skill_resource(skill=..., path=...)):\n" + "\n".join(lines)
                )
        blocks.append(block)
    return blocks


def _plan_context(conversation: Conversation) -> str:
    """Render the chat's persistent Focus Chain plan for the model."""
    plan = conversation.plan or []
    lines: list[str] = []
    for index, step in enumerate(plan, 1):
        if not isinstance(step, dict):
            continue
        text = str(step.get("text") or "").strip()
        if not text:
            continue
        status = str(step.get("status") or "pending")
        lines.append(f"{index}. [{status}] {text}")
    if not lines:
        return ""
    return (
        "Текущий план чата (Focus Chain). Держи статусы актуальными через update_plan "
        "(pending/in_progress/done):\n" + "\n".join(lines)
    )


def _estimate_messages_tokens(messages: Sequence[ProviderMessage]) -> int:
    """Deterministic language-aware token estimate for the in-flight tool loop."""
    from app.services.token_estimate import estimate_tokens

    total = 0
    for message in messages:
        total += estimate_tokens(message.content) + 4
        for call in message.tool_calls:
            total += estimate_tokens(call.name) + estimate_tokens(call.arguments) + 4
    return max(1, total + len(messages) * 4)


_TOOL_OUTPUT_PATH_RE = re.compile(r"tool-output/[A-Za-z0-9_.-]+")


def _prune_old_tool_outputs(
    messages: list[ProviderMessage],
    *,
    keep_recent: int = TOOL_PRUNE_KEEP_RECENT,
    max_chars: int = TOOL_PRUNE_MAX_CHARS,
) -> int:
    """Shorten older tool results in-place, keeping recent ones verbatim.

    Preserves the offloaded file path (``tool-output/...``) so the model can
    still read details with ``read_file``. Returns the number of pruned results.
    """
    indexes = [index for index, message in enumerate(messages) if message.role == "tool"]
    if len(indexes) <= keep_recent:
        return 0
    pruned = 0
    for index in indexes[:-keep_recent]:
        message = messages[index]
        if len(message.content) <= max_chars:
            continue
        match = _TOOL_OUTPUT_PATH_RE.search(message.content)
        reference = f"; полный вывод: {match.group(0)}" if match else ""
        messages[index] = replace(
            message,
            content=(
                message.content[:max_chars]
                + f"\n…[результат шага сокращён для контекста{reference}; "
                f"было {len(message.content)} символов]…"
            ),
        )
        pruned += 1
    return pruned


async def _offload_tool_content(
    conversation: Conversation,
    settings: Settings | None,
    skill: str,
    content: str,
) -> str:
    """Persist a large tool result to the chat workspace, return head/tail + path.

    Mirrors Claude Code: instead of dropping everything past a hard cap, the full
    output is written to the sandbox workspace and the model is told the path so
    it can read_file the details when needed.
    """
    if len(content) <= TOOL_OFFLOAD_CHARS:
        return content
    from starlette.concurrency import run_in_threadpool

    from app.services.code_sandbox import write_workspace_file

    safe = "".join(ch for ch in skill if ch.isalnum() or ch in "-_") or "tool"
    path = f"tool-output/{safe}-{uuid.uuid4().hex[:8]}.txt"
    runner = settings.sandbox_url if settings is not None else ""
    try:
        result = await run_in_threadpool(
            write_workspace_file, str(conversation.id), path, content, runner or ""
        )
    except Exception:  # noqa: BLE001 - offload is best-effort
        return content
    if not isinstance(result, dict) or result.get("status") != "ok":
        return content
    head = content[:TOOL_OFFLOAD_HEAD]
    tail = content[-TOOL_OFFLOAD_TAIL:]
    return (
        f"{head}\n\n"
        f"[…вывод обрезан ({len(content)} симв.). Полный текст сохранён в рабочей папке: "
        f"{path} — прочитай его через read_file, если нужны детали. …]\n\n{tail}"
    )


async def _recent_tool_context(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings | None = None,
    *,
    branch_id: uuid.UUID | None = None,
) -> str:
    """Tool history for the next request.

    When the execution journal is on, this is the real structured history of
    this thread (arguments, results, errors, branch-scoped). Otherwise it keeps
    the legacy bounded excerpt of the most recent successful ``tool_runs``.
    """
    if agent_journal.enabled(settings):
        history = await agent_journal.history_for_model(
            session,
            conversation,
            branch_id=branch_id,
            limit=settings.agent_journal_context_calls if settings is not None else 8,
            preview_chars=settings.agent_journal_preview_chars if settings is not None else 2000,
        )
        if history:
            return history

    from app.models.tool_run import ToolRun

    rows = await session.scalars(
        select(ToolRun)
        .where(
            ToolRun.conversation_id == conversation.id,
            ToolRun.status == "ok",
            ToolRun.result.is_not(None),
        )
        .order_by(ToolRun.created_at.desc())
        .limit(4)
    )
    blocks: list[str] = []
    total = 0
    for run in rows:
        text = (run.result or "").strip()
        if not text:
            continue
        snippet = text[:1800]
        blocks.append(f"[{run.skill_key}]\n{snippet}")
        total += len(snippet)
        if total >= 6000:
            break
    if not blocks:
        return ""
    ordered = "\n\n".join(reversed(blocks))
    return (
        "Результаты инструментов из предыдущих ходов этого чата (переиспользуй эти данные, "
        "не повторяй поиск/запрос без необходимости; дозапрашивай только недостающее):\n\n"
        + ordered
    )


async def _rebuild_chat_context(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
    model: str = "",
) -> list[ProviderMessage]:
    """Rebuild the request context after compaction for the one-shot "too long" retry.

    Main-thread chats only: mirrors the tail of ``prepare_chat`` so the retried
    request carries the freshly compacted summary instead of the stale context.
    Branch turns never reach this path (see the recovery guard above).
    """
    context = await build_context(session, conversation, settings)
    turn_blocks: list[str] = []
    attachments_context = await build_attachments_context(session, conversation, settings)
    if attachments_context:
        turn_blocks.append(attachments_context)
    rules_context = await build_project_rules_context(session, conversation, settings)
    if rules_context:
        turn_blocks.append(rules_context)
    last_user_text = (
        await session.scalar(
            select(Message.content)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == MessageRole.user,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.desc(), Message.created_at.desc())
            .limit(1)
        )
        or ""
    )
    try:
        from app.services.repo_map import build_repo_map_context

        repo_map_context = await build_repo_map_context(
            session, settings, conversation, query=last_user_text
        )
    except Exception:  # noqa: BLE001 - repo map is an optional aid
        logger.warning("repo_map_context_failed", exc_info=True)
        repo_map_context = ""
    if repo_map_context:
        turn_blocks.append(repo_map_context)
    try:
        from app.services.doc_retrieval import build_documents_retrieval_context

        retrieval_context = await build_documents_retrieval_context(
            session, settings, conversation, last_user_text
        )
    except Exception:  # noqa: BLE001 - retrieval must never break the chat
        logger.warning("doc_retrieval_hook_failed")
        retrieval_context = None
    if retrieval_context:
        turn_blocks.append(retrieval_context)
    resolved_user = await session.get(User, conversation.user_id)
    await _append_thread_tail(
        context,
        session,
        conversation,
        settings,
        branch_id=None,
        user=resolved_user,
        leading_blocks=turn_blocks,
    )
    # Re-attach images of the latest user turn after compaction, same as prepare_chat.
    last_user_id = await session.scalar(
        select(Message.id)
        .where(
            Message.conversation_id == conversation.id,
            Message.role == MessageRole.user,
            Message.branch_id.is_(None),
        )
        .order_by(Message.sequence.desc())
        .limit(1)
    )
    if last_user_id is not None and model and is_vision_model(model, settings):
        images = await _load_message_images(session, settings, last_user_id)
        if images:
            for index in range(len(context) - 1, -1, -1):
                if context[index].role == "user":
                    context[index] = replace(context[index], images=tuple(images))
                    break
    return context


def _set_constraint_reminder(messages: list[ProviderMessage], reminder: str) -> None:
    """Keep one explicit-constraints reminder as the last system message.

    Re-inserted before every model call (including after tool rounds) so the
    final answer is generated with the user's counts/formats fresh in context;
    older copies are removed to avoid prompt bloat.
    """
    if not reminder:
        return
    messages[:] = [
        message
        for message in messages
        if not (
            message.role == "system" and message.content.startswith(FINAL_CONSTRAINTS_HEADER + "\n")
        )
    ]
    messages.append(
        ProviderMessage(
            role="system",
            content=FINAL_CONSTRAINTS_HEADER + "\n" + reminder,
        )
    )


def _collect_critic_evidence(
    messages: Sequence[ProviderMessage],
    *,
    limit_chars: int = 6000,
) -> str:
    """Collect tool outputs and retrieved/attachment snippets for the critic."""
    from app.services.doc_retrieval import DOC_RETRIEVAL_HEADER

    parts: list[str] = []
    used = 0
    for message in reversed(messages):
        if used >= limit_chars:
            break
        text = ""
        if message.role == "tool" and message.content.strip():
            name = message.name or "tool"
            text = f"[{name}]\n{message.content.strip()[:1800]}"
        elif message.role == "system" and message.content.startswith(TURN_CONTEXT_HEADER):
            for marker in (DOC_RETRIEVAL_HEADER, ATTACHMENT_CONTEXT_HEADER):
                start = message.content.find(marker)
                if start >= 0:
                    text += message.content[start : start + 1800]
        if not text:
            continue
        remaining = limit_chars - used
        if len(text) > remaining:
            text = text[:remaining]
        parts.append(text)
        used += len(text)
    return "\n\n".join(reversed(parts))


async def _append_thread_tail(
    context: list[ProviderMessage],
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
    *,
    branch_id: uuid.UUID | None,
    user: User | None,
    leading_blocks: Sequence[str] = (),
) -> None:
    """Append one structured per-turn context block shared by prepare_chat and retry.

    All dynamic system context (attachments, rules, retrieval, repo map, recent
    tool history, plan, mode instructions, platform hints, memory, tuning and
    user skills) goes into one message instead of a dozen competing system
    messages. The stable base prompt stays separate for provider caching.
    """
    blocks: list[str] = [block for block in leading_blocks if block and block.strip()]
    tools_context = await _recent_tool_context(session, conversation, settings, branch_id=branch_id)
    if tools_context:
        blocks.append(tools_context)
    plan_context = _plan_context(conversation)
    if plan_context:
        blocks.append(plan_context)
    if conversation.research_mode:
        blocks.append(RESEARCH_CONTEXT_HEADER + "\n" + RESEARCH_INSTRUCTION)
    if conversation.plan_mode:
        blocks.append(PLAN_MODE_HEADER + "\n" + PLAN_MODE_INSTRUCTION)
    if conversation.project_id is not None:
        try:
            project = await session.get(Project, conversation.project_id)
        except Exception:  # noqa: BLE001 - project lookup is an optional aid
            project = None
        if project is not None and (project.mode or "files") == "code":
            blocks.append(CODE_MODE_HEADER + "\n" + CODE_MODE_INSTRUCTION)
    blocks.append(_platform_hints_text(settings))
    if user is not None:
        from app.services.agent_tuning import tuning_context
        from app.services.user_memory import build_memory_context

        try:
            memory_block = await build_memory_context(
                session, user.id, conversation.project_id, settings
            )
        except Exception:  # noqa: BLE001 - memory is an optional aid
            logger.warning("memory_context_failed", exc_info=True)
            memory_block = ""
        if memory_block:
            blocks.append(memory_block)
        tuning_block = await tuning_context(session, user.id)
        if tuning_block:
            blocks.append(tuning_block)
    blocks.extend(await _user_skill_overlays(session, user, conversation.agent_key))
    if blocks:
        context.append(
            ProviderMessage(
                role="system",
                content=TURN_CONTEXT_HEADER + "\n\n" + "\n\n".join(blocks),
            )
        )


def _provider_stream(
    provider: ChatProvider,
    messages: Sequence[ProviderMessage],
    model: str,
    tools: Sequence[ToolSpec],
) -> AsyncIterator[ProviderChunk]:
    if tools:
        return provider.stream(messages, model, tools)
    return provider.stream(messages, model)


async def _close_stream_iterator(iterator: Any) -> None:
    """Best-effort close of a provider stream when a loop guard aborts it."""
    close = getattr(iterator, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception:  # noqa: BLE001 - aborting a broken stream must not fail the turn
        pass


async def _check_code_asserts(
    user_prompt: str,
    answer: str,
    settings: Settings | None,
) -> str | None:
    """Run a single Python code block with asserts in the isolated sandbox.

    Only applied when the user asked for Python/code with assertions and the
    answer has exactly one ``python`` block. Infrastructure errors or timeouts
    are ignored (fail-open); a real assertion/syntax failure becomes a
    constraint violation so the model can fix its code once.
    """
    if settings is None:
        return None
    low = (user_prompt or "").lower()
    if "assert" not in low or ("python" not in low and "код" not in low):
        return None
    blocks = re.findall(r"```python\s*\n(.*?)```", answer or "", re.DOTALL)
    if len(blocks) != 1 or "assert" not in blocks[0] or len(blocks[0]) > 20_000:
        return None
    from app.services.code_sandbox import SandboxLimits
    from app.services.code_sandbox import run_python as run_in_sandbox

    result = await asyncio.to_thread(
        run_in_sandbox,
        blocks[0],
        SandboxLimits(timeout_seconds=5),
        settings.sandbox_url,
        "",
    )
    if result.get("status") != "failed":
        return None
    stderr = str(result.get("stderr") or "")
    if "песочница недоступна" in stderr:
        return None
    output = ("\n".join(part for part in (str(result.get("stdout") or ""), stderr) if part)).strip()
    return "проверка примеров assert не прошла: " + (output[-600:] or "код завершился с ошибкой")


def _merge_tool_calls(calls: Sequence[ToolCall]) -> list[ToolCall]:
    merged: dict[str, ToolCall] = {}
    for call in calls:
        merged[call.id or call.name] = call
    return list(merged.values())


_RAW_TOOL_MARKUP_RE = re.compile(
    r"<\s*[|｜]\s*DSML\s*[|｜]|"
    r"<\s*[|｜]\s*(?:tool|function)\s*[_\- ]?calls?\s*[|｜>]",
    re.IGNORECASE,
)
_RAW_TOOL_CLOSE_RE = re.compile(
    r"</\s*[|｜]\s*DSML\s*[|｜][^>]*>|"
    r"</\s*[|｜]\s*(?:tool|function)\s*[_\- ]?calls?\s*[|｜>]",
    re.IGNORECASE,
)


def _looks_like_raw_tool_markup(text: str) -> bool:
    """True when the model leaked tool-call syntax as plain answer text."""
    return bool(text and _RAW_TOOL_MARKUP_RE.search(text))


def _strip_raw_tool_markup(text: str) -> str:
    """Remove leaked DSML/tool-call markup (including nested tags) from text."""
    cleaned = text or ""
    while True:
        start = _RAW_TOOL_MARKUP_RE.search(cleaned)
        if start is None:
            break
        end = None
        for match in _RAW_TOOL_CLOSE_RE.finditer(cleaned, start.end()):
            end = match
        if end is None:
            # Unclosed markup: drop everything from the leak to the end.
            cleaned = cleaned[: start.start()]
            break
        cleaned = cleaned[: start.start()] + cleaned[end.end() :]
    cleaned = _RAW_TOOL_CLOSE_RE.sub("", cleaned)
    return cleaned.strip()


def _has_malformed_arguments(calls: Sequence[ToolCall]) -> bool:
    """True when at least one tool call carries non-JSON / non-object arguments.

    Streamed tool-call arguments are JSON; if the model hits the output-token
    limit mid-call the tail is missing and ``json.loads`` fails. Such a call must
    not be executed blindly — the caller retries once asking for a smaller call.
    """
    for call in calls:
        raw = call.arguments
        text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        try:
            value = json.loads(text or "{}")
        except (TypeError, json.JSONDecodeError):
            return True
        if not isinstance(value, dict):
            return True
    return False


def _attachment_ids_from_payload(
    payload: dict[str, Any] | None,
) -> tuple[uuid.UUID, ...]:
    """Extract the ``attachment_id`` a skill reports in its result payload.

    Skills such as doc_generate / create_drawio / generate_image store a real
    file during the reply and return the new attachment row's id so it can be
    bound to the assistant message. Malformed or missing ids are ignored.
    """
    if not payload:
        return ()
    ids: list[uuid.UUID] = []
    raw = payload.get("attachment_id")
    if raw is not None:
        try:
            ids.append(uuid.UUID(str(raw)))
        except (AttributeError, TypeError, ValueError):
            pass
    # Multi-file skills (create_diagram with formats=["svg","drawio"]) list every
    # generated attachment in `files`; bind them all to the assistant message.
    files = payload.get("files")
    if isinstance(files, list):
        for item in files:
            if isinstance(item, dict) and item.get("attachment_id") is not None:
                try:
                    ids.append(uuid.UUID(str(item["attachment_id"])))
                except (AttributeError, TypeError, ValueError):
                    continue
    return tuple(dict.fromkeys(ids))


def _tool_call_signature(call: ToolCall) -> str:
    """Stable key for a tool call (skill + canonical arguments)."""
    try:
        arguments = _safe_arguments(call.arguments)
        normalized = json.dumps(arguments, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - malformed args still need a key
        normalized = str(call.arguments or "")
    return f"{call.name}:{normalized}"


def _urls_from_tool_call(call: ToolCall) -> list[str]:
    """URLs requested by fetch_url/browser_read (for failed-URL memory)."""
    if call.name not in {"fetch_url", "browser_read"}:
        return []
    try:
        arguments = _safe_arguments(call.arguments)
    except Exception:  # noqa: BLE001
        return []
    urls: list[str] = []
    raw_url = arguments.get("url")
    if isinstance(raw_url, str) and raw_url.strip():
        urls.append(raw_url.strip())
    raw_urls = arguments.get("urls")
    if isinstance(raw_urls, list):
        urls.extend(item.strip() for item in raw_urls if isinstance(item, str) and item.strip())
    return list(dict.fromkeys(urls))


async def _verify_artifact_outcome(
    session: AsyncSession,
    conversation: Conversation,
    skill_key: str,
    result: Any,
    settings: Settings | None,
) -> str | None:
    """Post-condition for file-producing skills: a real attachment must exist.

    The model often reports success when a handler returned ok but the file was
    not actually stored/attached. Verify attachment -> workspace file -> disk
    bytes (and <svg> for SVG producers) before turning the call into success.
    """
    if skill_key not in _REPEAT_LIMITED_FILE_SKILLS:
        return None
    payload = getattr(result, "payload", None)
    attachment_ids = _attachment_ids_from_payload(payload)
    if not attachment_ids:
        return (
            f"{skill_key}: инструмент сообщил об успехе, но файл не создан и не прикреплён к чату"
        )
    from app.models.attachment import ConversationAttachment as _Attachment
    from app.models.workspace import WorkspaceFile as _WorkspaceFile
    from app.services.workspace import resolve_file_path

    resolved_settings = settings or get_settings()
    for attachment_id in attachment_ids:
        attachment = await session.get(_Attachment, attachment_id)
        if attachment is None or attachment.conversation_id != conversation.id:
            return f"{skill_key}: созданный файл не привязан к этому чату"
        file_row = await session.get(_WorkspaceFile, attachment.file_id)
        if file_row is None or int(file_row.size_bytes or 0) <= 0:
            return f"{skill_key}: созданный файл пуст или не сохранён"
        try:
            path = resolve_file_path(resolved_settings, file_row)
            if not path.is_file() or path.stat().st_size <= 0:
                return f"{skill_key}: файл отсутствует на диске"
            if skill_key in _SVG_SKILLS and path.suffix.lower() == ".svg":
                head = await asyncio.to_thread(lambda p=path: p.read_bytes()[:600])
                if b"<svg" not in head.lower():
                    return f"{skill_key}: созданный SVG-файл некорректен"
        except Exception:  # noqa: BLE001 - verification failure is a tool error
            return f"{skill_key}: не удалось проверить сохранённый файл"
    return None


async def _execute_parallel_tool_calls(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    allowed: dict[str, Any],
    calls: Sequence[ToolCall],
    settings: Settings | None,
    connections: dict[str, set] | None,
    *,
    collector: list[Any] | None = None,
) -> dict[int, ToolOutcome]:
    """Run stateless read-only tool calls concurrently, each in its own session."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    if collector is None:
        collector = session.info.get("turn_tool_run_ids")
    # Collapse identical calls within the batch to one network request.
    groups: dict[str, list[int]] = {}
    for index, call in enumerate(calls):
        groups.setdefault(_tool_call_signature(call), []).append(index)
    bind = session.bind
    if bind is None:
        return {}

    async def run_group(indices: list[int]) -> tuple[list[int], ToolOutcome]:
        call = calls[indices[0]]
        factory = async_sessionmaker(bind=bind, expire_on_commit=False)
        async with factory() as child:
            if isinstance(collector, list):
                child.info["turn_tool_run_ids"] = collector
            try:
                outcome = await _execute_tool_call(
                    child,
                    user,
                    conversation,
                    allowed,
                    call,
                    settings,
                    connections,
                )
            except Exception:  # noqa: BLE001 - one failed call must not cancel the batch
                logger.exception(
                    "parallel tool call crashed conversation=%s skill=%s",
                    conversation.id,
                    call.name,
                )
                try:
                    await child.rollback()
                except Exception:  # noqa: BLE001
                    pass
                outcome = ToolOutcome(
                    status="error",
                    content=f"Инструмент {call.name} завершился внутренней ошибкой.",
                    summary="ошибка инструмента",
                )
        return indices, outcome

    results = await asyncio.gather(*(run_group(indices) for indices in groups.values()))
    outcomes: dict[int, ToolOutcome] = {}
    for indices, outcome in results:
        outcomes[indices[0]] = outcome
        for duplicate in indices[1:]:
            outcomes[duplicate] = ToolOutcome(
                status=outcome.status,
                content=outcome.content,
                summary=f"{outcome.summary} (повторный вызов: результат из кэша)",
                attachment_ids=outcome.attachment_ids,
                detail=outcome.detail,
                pending_tool_id=outcome.pending_tool_id,
                pending_arguments=outcome.pending_arguments,
                tool_run_id=None,
            )
    return outcomes


def _detail_from_payload(skill_key: str, payload: dict[str, Any] | None) -> str | None:
    """Short UI detail for the step feed (currently the sandbox stdout/stderr)."""
    if not payload or skill_key != "run_python":
        return None
    parts: list[str] = []
    stdout = payload.get("stdout")
    stderr = payload.get("stderr")
    if isinstance(stdout, str) and stdout.strip():
        parts.append(stdout.strip())
    if isinstance(stderr, str) and stderr.strip():
        parts.append(stderr.strip())
    detail = "\n".join(parts).strip()
    return detail[:1500] if detail else None


async def _bind_generated_attachments(
    session: AsyncSession,
    conversation: Conversation,
    attachment_ids: set[uuid.UUID],
    message_id: uuid.UUID,
) -> None:
    """Bind attachments a skill created during the reply to the assistant message.

    Idempotent: duplicate ids are collapsed into one update and already-bound
    rows (``message_id`` not NULL) are left untouched. The update is scoped to
    the conversation so another chat's attachments are never stolen.
    """
    if not attachment_ids:
        return
    await session.execute(
        update(ConversationAttachment)
        .where(
            ConversationAttachment.id.in_(attachment_ids),
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.message_id.is_(None),
        )
        .values(message_id=message_id)
    )
    await session.commit()


async def _attach_orphan_note(
    session: AsyncSession,
    conversation: Conversation,
    branch: ConversationBranch | None,
    attachment_ids: set[uuid.UUID],
) -> None:
    """Keep files a skill produced when the reply itself failed/empty.

    Without this the attachments stay unbound (a free composer chip) until the
    next message. We store a short assistant note that names them and bind the
    files to it, so they belong to the reply that produced them.
    """
    if not attachment_ids:
        return
    from app.models.workspace import WorkspaceFile as _WF

    file_ids = (
        await session.scalars(
            select(ConversationAttachment.file_id).where(
                ConversationAttachment.id.in_(attachment_ids)
            )
        )
    ).all()
    names = (
        [
            name
            for name in (await session.scalars(select(_WF.name).where(_WF.id.in_(file_ids)))).all()
            if name
        ]
        if file_ids
        else []
    )
    condition = Message.branch_id.is_(None) if branch is None else Message.branch_id == branch.id
    last_sequence = (
        await session.scalar(
            select(func.max(Message.sequence)).where(
                Message.conversation_id == conversation.id, condition
            )
        )
        or 0
    )
    content = "Файлы готовы, но ответ модели не сформирован."
    if names:
        content += " Сохранено: " + ", ".join(f"`{name}`" for name in names)
    note = Message(
        conversation_id=conversation.id,
        branch_id=branch.id if branch is not None else None,
        sequence=last_sequence + 1,
        role=MessageRole.assistant,
        content=content,
        model=conversation.model,
    )
    conversation.updated_at = datetime.now(UTC)
    session.add(note)
    await session.commit()
    await session.refresh(note)
    await _bind_generated_attachments(session, conversation, attachment_ids, note.id)


async def _record_hook_audit(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    result: HookResult,
    *,
    skill_key: str = "",
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> None:
    """Persist a hook execution as a tool run (visible in "Ход выполнения")."""
    hook = result.hook
    arguments: dict[str, Any] = {
        "hook": hook.name,
        "command": list(hook.command),
    }
    if skill_key:
        arguments["skill"] = skill_key
    content = result.output
    await _persist(
        session,
        user,
        conversation,
        skill_key=f"hook:{hook.event}"[:64],
        arguments=arguments,
        status="ok" if result.ok else "error",
        result=content if result.ok else None,
        error=None if result.ok else result.failure_text,
        summary=result.summary[:300],
        detail=content[:4000] if content else None,
    )
    if journal_session is not None and journal_run_id is not None:
        try:
            await agent_journal.append_event(
                journal_session,
                journal_run_id,
                "hook",
                {
                    "hook": hook.name,
                    "event": hook.event,
                    "skill": skill_key or None,
                    "ok": result.ok,
                    "status": result.status,
                    "exit_code": result.exit_code,
                    "summary": result.summary,
                    "duration_ms": result.duration_ms,
                },
            )
        except Exception:  # noqa: BLE001 - journal must never break hooks
            logger.warning("hook_journal_event_failed", exc_info=True)


async def _load_hooks_config(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    settings: Settings | None,
    *,
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> HooksConfig:
    config = await load_project_hooks(session, conversation, settings)
    if not config.error:
        return config
    seen = session.info.get("turn_hook_config_errors")
    if seen is None:
        seen = set()
        session.info["turn_hook_config_errors"] = seen
    if config.error not in seen:
        seen.add(config.error)
        logger.warning(
            "agent_hooks_config_error conversation=%s error=%s",
            conversation.id,
            config.error,
        )
        await _persist(
            session,
            user,
            conversation,
            skill_key="hook:config",
            arguments={},
            status="error",
            error=config.error,
            summary=f"хуки не загружены: {config.error}"[:300],
        )
        if journal_session is not None and journal_run_id is not None:
            try:
                await agent_journal.append_event(
                    journal_session,
                    journal_run_id,
                    "hook",
                    {"event": "config", "ok": False, "error": config.error},
                )
            except Exception:  # noqa: BLE001
                logger.warning("hook_journal_event_failed", exc_info=True)
    return config


async def _run_pre_tool_hooks(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    settings: Settings | None,
    skill_key: str,
    *,
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> tuple[str | None, list[str]]:
    config = await _load_hooks_config(
        session,
        user,
        conversation,
        settings,
        journal_session=journal_session,
        journal_run_id=journal_run_id,
    )
    warnings: list[str] = []
    for hook in config.matching("pre_tool", skill_key):
        result = await execute_hook(conversation, hook, settings)
        await _record_hook_audit(
            session,
            user,
            conversation,
            result,
            skill_key=skill_key,
            journal_session=journal_session,
            journal_run_id=journal_run_id,
        )
        if not result.ok:
            if hook.on_failure == "block":
                return result.failure_text, warnings
            warnings.append(result.failure_text)
    return None, warnings


def _append_hook_warnings(outcome: ToolOutcome, warnings: list[str]) -> ToolOutcome:
    if not warnings:
        return outcome
    note = "\n\n[hooks] " + " | ".join(warnings)
    content = _truncate(outcome.content + note, MAX_TOOL_MESSAGE_CHARS)
    first = warnings[0]
    summary = f"{outcome.summary[:260]}; хук: {first[:120]}" if outcome.summary else first[:300]
    return replace(outcome, content=content, summary=summary)


async def _run_post_tool_hooks(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    settings: Settings | None,
    skill_key: str,
    outcome: ToolOutcome,
    *,
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> ToolOutcome:
    if outcome.status != "ok":
        return outcome
    config = await _load_hooks_config(
        session,
        user,
        conversation,
        settings,
        journal_session=journal_session,
        journal_run_id=journal_run_id,
    )
    warnings: list[str] = []
    for hook in config.matching("post_tool", skill_key):
        result = await execute_hook(conversation, hook, settings)
        await _record_hook_audit(
            session,
            user,
            conversation,
            result,
            skill_key=skill_key,
            journal_session=journal_session,
            journal_run_id=journal_run_id,
        )
        if not result.ok:
            warnings.append(result.failure_text)
    return _append_hook_warnings(outcome, warnings)


async def _run_stop_hooks(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    settings: Settings | None,
    *,
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> tuple[list[str], list[str]]:
    config = await _load_hooks_config(
        session,
        user,
        conversation,
        settings,
        journal_session=journal_session,
        journal_run_id=journal_run_id,
    )
    blocking: list[str] = []
    warnings: list[str] = []
    for hook in config.matching("stop"):
        result = await execute_hook(conversation, hook, settings)
        await _record_hook_audit(
            session,
            user,
            conversation,
            result,
            journal_session=journal_session,
            journal_run_id=journal_run_id,
        )
        if result.ok:
            continue
        if hook.on_failure == "block":
            blocking.append(result.failure_text)
        else:
            warnings.append(result.failure_text)
    return blocking, warnings


async def _execute_tool_call(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    allowed: dict[str, Skill],
    call: ToolCall,
    settings: Settings | None = None,
    connections: dict[str, set] | None = None,
    *,
    approval: ToolApproval | None = None,
    hooks_enabled: bool = True,
    journal_session: AsyncSession | None = None,
    journal_run_id: uuid.UUID | None = None,
) -> ToolOutcome:
    arguments = action_arguments(_safe_arguments(call.arguments))
    skill = allowed.get(call.name)

    if skill is None:
        if get_skill(call.name) is not None:
            error = f"инструмент {call.name} недоступен для этой роли"
        else:
            error = f"неизвестный инструмент: {call.name}"
        return await _record_error(session, user, conversation, call, arguments, error)

    # Plan/Act hard gate (stage 9): before confirmation/permission checks and
    # execution. Mutating skills are rejected as a normal error outcome so the
    # turn keeps running, the call is journaled, and no pending tool is created.
    if conversation.plan_mode and skill.key not in PLAN_MODE_READ_ONLY_SKILLS:
        error = PLAN_MODE_BLOCKED_TEMPLATE.format(skill=skill.key)
        return await _record_error(session, user, conversation, call, arguments, error)

    # Server-side tool allowlist (skills-platform plan, S2): a bound user skill's
    # non-empty allowlist bounds this agent's tool set regardless of the prompt
    # text. Only restricts when a real user skill matching this chat declares a
    # non-empty allowlist; chats with no matching user skill are a no-op.
    if user is not None:
        from app.services.user_skills import user_skill_allowlist

        allowlist = await user_skill_allowlist(session, user.id, conversation.agent_key)
        if allowlist and call.name not in allowlist:
            error = f"инструмент {call.name} не входит в разрешённый список этого скила"
            return await _record_error(session, user, conversation, call, arguments, error)

    # Per-turn subagent budget (OpenCode-style task tool, but bounded): the
    # model cannot spawn more than the configured number of subagents per turn.
    if skill.key == "run_subagent" and settings is not None:
        used_subagents = int(session.info.get("turn_subagent_calls", 0) or 0)
        limit = settings.agent_max_subagents_per_turn
        if used_subagents >= limit:
            return await _record_error(
                session,
                user,
                conversation,
                call,
                arguments,
                f"Лимит субагентов на один ход исчерпан ({limit}).",
            )
        session.info["turn_subagent_calls"] = used_subagents + 1

    # Consent is a server-issued approval (see services/tool_approval.py); a
    # `confirm: true` that arrived inside the model's arguments was stripped
    # above and is NOT consent. `critical` skills still need a separate path.
    owner_id = user.id if user is not None else conversation.user_id
    if approval is not None and not approval.matches(
        user_id=owner_id,
        conversation_id=conversation.id,
        skill_key=skill.key,
        arguments=arguments,
    ):
        error = "подтверждение не соответствует этому действию"
        return await _record_error(session, user, conversation, call, arguments, error)

    from app.services.agent_permissions import evaluate as evaluate_permission

    policy = await evaluate_permission(session, conversation, skill, arguments, settings)
    if policy.decision == "deny":
        error = f"инструмент {skill.key} запрещён политикой ({policy.source})"
        return await _record_error(session, user, conversation, call, arguments, error)
    if policy.decision == "ask" and approval is None:
        # Record the call and let the UI ask the user. The dialog resolves it via
        # POST /conversations/{id}/pending-tools/{pid}/resolve (approve/reject).
        from app.models.pending_tool import PendingTool

        pending = PendingTool(
            conversation_id=conversation.id,
            user_id=owner_id,
            skill_key=skill.key,
            arguments=arguments,
            summary=f"{skill.name}: {_pending_action(arguments)}"[:500],
        )
        session.add(pending)
        await session.commit()
        return ToolOutcome(
            status="pending",
            content=(
                f"Инструмент {skill.key} требует подтверждения пользователя. "
                "Кратко опиши действие и попроси подтвердить его в интерфейсе."
            ),
            summary=pending.summary,
            pending_tool_id=pending.id,
            pending_arguments=arguments,
        )

    # Handlers still check `confirm` as a local sanity gate (Step 2.3.1), but the
    # value is minted here only after a server approval or an explicit policy
    # (project permission / owner auto-approve). The model can never set it.
    approved_by_server = approval is not None or policy.decision == "allow"
    execution_arguments = (
        {**arguments, "confirm": True}
        if skill.danger == "confirm" and approved_by_server
        else arguments
    )

    pre_warnings: list[str] = []
    if hooks_enabled:
        pre_error, pre_warnings = await _run_pre_tool_hooks(
            session,
            user,
            conversation,
            settings,
            skill.key,
            journal_session=journal_session,
            journal_run_id=journal_run_id,
        )
        if pre_error:
            return await _record_error(session, user, conversation, call, arguments, pre_error)

    # Built-in hook (v1): tests before commit. If tests fail, the commit is
    # blocked instead of silently committing broken code.
    if (
        skill.key == "git_commit"
        and settings is not None
        and settings.hooks_tests_before_commit
        and "run_project_tests" in allowed
    ):
        hook_call = ToolCall(id=f"{call.id}-hook-tests", name="run_project_tests", arguments="{}")
        tests = await _execute_tool_call(
            session,
            user,
            conversation,
            allowed,
            hook_call,
            settings=settings,
            hooks_enabled=False,
        )
        if tests.status != "ok":
            error = "хук: тесты не прошли — коммит отменён"
            return await _record_error(session, user, conversation, call, arguments, error)

    # Effective executor resolution (skills-platform plan, Parts G + J). Two
    # independent signals decide where this call runs:
    #
    # 1. ``user_device_code`` (evaluated FIRST, takes priority): a *bound user
    #    skill's* device-only marker redirects a catalog code key
    #    (run_python / write_file / read_file) to an online device's ``skill.run``
    #    sandbox even though the catalog declares executors [server] for Platform
    #    roles (J.7 #2/#4). Dispatch here gates on the ``skill.run`` capability
    #    (the mechanism a device exposes), not on the availability gate's
    #    ``code.compile``.
    # 2. ``can_run_on_server``: the catalog skill's *own* declared executors. It
    #    only matters when no user-skill code marker is active: a Platform skill
    #    with executors [server] short-circuits to the server handler below; a
    #    skill genuinely declared device-only hits the S1 availability gate
    #    (``available_executors_for_skill``), which maps code skills to the
    #    ``code.compile`` capability for the general availability check.
    from app.services.user_skills import user_skill_runs_on_device

    user_device_code = (
        await user_skill_runs_on_device(session, user.id, conversation.agent_key, skill)
        if user is not None
        else False
    )

    if user_device_code:
        # A bound user skill marks this code skill device-only (J.7 #2): the
        # call MUST go to the device - there is NO server fallback (#4), even if
        # the catalog entry grants ``server``. Without an online device declaring
        # ``skill.run`` we report the honest reason and stop.
        from app.services.agents import online_devices_for_capability
        from app.services.device_routing import (
            SpeechDeviceUnavailableError,
            dispatch_and_wait,
            pick_device,
        )

        devices = await online_devices_for_capability(
            session, user.id, connections or {}, "skill.run"
        )
        device = pick_device(devices, None)
        if device is None:
            error = f"инструмент {call.name} недоступен: требуется устройство"
            return await _record_error(session, user, conversation, call, arguments, error)
        try:
            result = await dispatch_and_wait(
                session,
                user,
                connections or {},
                device,
                tool=skill.key,
                arguments=execution_arguments,
                kind="skill_run",
                timeout_seconds=_DEVICE_SKILL_ROUTE_TIMEOUT_SECONDS,
            )
        except SpeechDeviceUnavailableError as exc:
            # The device did not answer within the routing deadline (e.g. it went
            # silent past 60s). Surface it as an honest tool error so the SSE
            # stream does not abort; the model can ask the user to retry later.
            logger.warning("device skill_run %s did not answer: %s", skill.key, exc)
            return await _record_error(
                session,
                user,
                conversation,
                call,
                arguments,
                "устройство не ответило, попробуйте позже",
            )
        device_outcome = await _handle_device_skill_result(
            session, user, conversation, call, arguments, skill, result
        )
        if hooks_enabled:
            device_outcome = await _run_post_tool_hooks(
                session,
                user,
                conversation,
                settings,
                skill.key,
                device_outcome,
                journal_session=journal_session,
                journal_run_id=journal_run_id,
            )
        return _append_hook_warnings(device_outcome, pre_warnings)

    # Executor availability gate (skill trust-tiers plan, Part G): reached only
    # when no user-skill device marker redirected the call above. A skill that
    # does not declare the server executor is only dispatchable when one of its
    # listed executors (cloud/device) is currently available; otherwise we report
    # the honest reason instead of running it.
    if not can_run_on_server(skill):
        if user is None:
            return await _record_error(
                session,
                user,
                conversation,
                call,
                arguments,
                "не удалось определить пользователя для инструмента",
            )
        available = await available_executors_for_skill(
            session,
            user,
            connections or {},
            skill,
            settings,
        )
        if not available:
            error = f"инструмент {call.name} недоступен: требуется устройство"
            return await _record_error(session, user, conversation, call, arguments, error)

    handler = get_handler(skill.key)
    if handler is None:
        return await _record_error(
            session,
            user,
            conversation,
            call,
            arguments,
            f"для инструмента {skill.key} нет обработчика",
        )
    if user is None:
        return await _record_error(
            session,
            user,
            conversation,
            call,
            arguments,
            "не удалось определить пользователя для инструмента",
        )

    try:
        result = await handler(
            SkillContext(
                session=session,
                user=user,
                conversation=conversation,
                settings=settings,
                arguments=execution_arguments,
            ),
            execution_arguments,
        )
    except SkillError as exc:
        return await _record_error(session, user, conversation, call, arguments, str(exc))
    except Exception:
        logger.exception("skill %s failed for conversation %s", skill.key, conversation.id)
        try:
            return await _record_error(
                session,
                user,
                conversation,
                call,
                arguments,
                "не удалось выполнить инструмент",
            )
        except Exception:
            # A DB error can leave the transaction unusable; recover with a plain
            # outcome so one tool never aborts the whole stream (BUG-031).
            await session.rollback()
            return ToolOutcome(
                status="error",
                content=f"Инструмент {call.name} завершился внутренней ошибкой.",
                summary="ошибка инструмента",
            )

    artifact_error = await _verify_artifact_outcome(
        session, conversation, skill.key, result, settings
    )
    if artifact_error:
        return await _record_error(session, user, conversation, call, arguments, artifact_error)

    content = _serialize_result(result)
    detail = _detail_from_payload(skill.key, result.payload)
    tool_run_id = await _persist(
        session,
        user,
        conversation,
        skill_key=skill.key,
        arguments=arguments,
        status="ok",
        result=content,
        summary=result.summary,
        detail=detail,
    )
    outcome = ToolOutcome(
        status="ok",
        content=content,
        summary=result.summary,
        attachment_ids=_attachment_ids_from_payload(result.payload),
        detail=detail,
        tool_run_id=tool_run_id,
    )
    if hooks_enabled:
        outcome = await _run_post_tool_hooks(
            session,
            user,
            conversation,
            settings,
            skill.key,
            outcome,
            journal_session=journal_session,
            journal_run_id=journal_run_id,
        )
    return _append_hook_warnings(outcome, pre_warnings)


async def _handle_device_skill_result(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    call: ToolCall,
    arguments: dict[str, Any],
    skill: Skill,
    result: dict[str, Any],
) -> ToolOutcome:
    """Persist and surface a device ``skill_run`` dispatch outcome (Part J).

    A terminal ``ok`` on the device is recorded as an ``ok`` tool run whose
    result is the device's stdout; failed/cancelled device statuses become an
    ``error`` tool run so the model sees an honest explanation instead of a
    silent absence.
    """
    if result.get("status") == "ok" and not result.get("error"):
        content = result.get("output") or "Инструмент выполнен на устройстве."
        tool_run_id = await _persist(
            session,
            user,
            conversation,
            skill_key=skill.key,
            arguments=arguments,
            status="ok",
            result=content,
            summary="Выполнено на устройстве",
            detail=content,
        )
        return ToolOutcome(
            status="ok",
            content=content,
            summary="Выполнено на устройстве",
            detail=content,
            tool_run_id=tool_run_id,
        )
    error = result.get("error") or "устройство не завершило выполнение инструмента"
    return await _record_error(session, user, conversation, call, arguments, str(error))


async def _record_error(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    call: ToolCall,
    arguments: dict[str, Any],
    error: str,
) -> ToolOutcome:
    content = _truncate(
        json.dumps({"error": error}, ensure_ascii=False),
        MAX_TOOL_MESSAGE_CHARS,
    )
    tool_run_id = await _persist(
        session,
        user,
        conversation,
        skill_key=call.name[:64],
        arguments=arguments,
        status="error",
        error=error,
        summary=error[:300],
    )
    return ToolOutcome(status="error", content=content, summary=error, tool_run_id=tool_run_id)


async def _persist(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    *,
    skill_key: str,
    arguments: dict[str, Any],
    status: str,
    result: str | None = None,
    error: str | None = None,
    summary: str | None = None,
    detail: str | None = None,
) -> uuid.UUID | None:
    if user is None:
        return None
    try:
        run = await record_tool_run(
            session,
            user_id=user.id,
            conversation_id=conversation.id,
            skill_key=skill_key,
            arguments=arguments,
            status=status,
            result=result,
            error=error,
            summary=summary,
            detail=detail,
        )
        collector = session.info.get("turn_tool_run_ids")
        if isinstance(collector, list):
            collector.append(run.id)
        return run.id
    except Exception:
        logger.exception("failed to persist tool run for conversation %s", conversation.id)
        return None


def _safe_arguments(raw: str) -> dict[str, Any]:
    raw_text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    try:
        value = json.loads(raw_text or "{}")
    except (TypeError, json.JSONDecodeError):
        return {"raw": _truncate(raw_text, MAX_RAW_ARGUMENTS_CHARS)}
    if not isinstance(value, dict):
        return {"raw": _truncate(raw_text, MAX_RAW_ARGUMENTS_CHARS)}
    return value


def _pending_action(arguments: dict[str, Any]) -> str:
    """Short human-readable description of a pending skill's arguments."""
    parts: list[str] = []
    keys = (
        "name",
        "path",
        "folder",
        "new_name",
        "title",
        "preset_key",
        "model",
        "role_key",
        "command",
        "code",
        "content",
    )
    for key in keys:
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            text = " ".join(value.split())
            parts.append(text[:160])
    return ", ".join(parts)[:300] or "подтвердите действие"


def _serialize_result(result: SkillResult) -> str:
    payload = {"summary": result.summary, "data": result.payload}
    text = json.dumps(payload, ensure_ascii=False, default=str)
    return _truncate(text, MAX_TOOL_MESSAGE_CHARS)


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


def _capitalize_first(text: str) -> str:
    """Capitalize only the first letter, leaving the rest untouched."""
    return text[:1].upper() + text[1:] if text else text


def _strip_leading_greeting(text: str) -> str:
    """Drop leading greetings/addresses such as «Привет,» or «Hi,» case-insensitively.

    Repeats so stacked greetings (e.g. «Привет, привет, …») are fully removed.
    An empty or greeting-only input yields an empty string.
    """
    value = text.strip()
    for _ in range(5):  # guard against pathological inputs
        stripped = value
        lowered = value.casefold()
        for phrase in _DOUBLE_WORD_GREETINGS:
            if lowered.startswith(phrase):
                stripped = value[len(phrase) :]
                break
        else:
            first, _, rest = value.partition(" ")
            token = first.strip(_QUOTES).strip(_GREETING_PUNCTUATION).casefold()
            if token in _LEADING_GREETINGS:
                stripped = rest
            else:
                return value
        value = stripped.lstrip(_GREETING_PUNCTUATION).strip()
    return value


def _is_meaningful_title(text: str) -> bool:
    """A title is usable only when it carries a subject: at least 3 chars, has a
    letter and is not merely a single greeting/service word."""
    if len(text) < 3:
        return False
    if not any(char.isalpha() for char in text):
        return False
    return text.casefold().strip(_GREETING_PUNCTUATION) not in _GREETING_ONLY_WORDS


def _title_from(content: str) -> str:
    compact = _strip_leading_greeting(" ".join(content.split()))
    if not compact:
        return CHAT_TITLE_FALLBACK
    if len(compact) <= CHAT_TITLE_MAX_CHARS:
        return _capitalize_first(compact)
    cut = compact[:CHAT_TITLE_MAX_CHARS]
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return _capitalize_first(cut.rstrip(_GREETING_PUNCTUATION)) + "..."


def _title_generation_model(
    settings: Settings,
    conversation_model: str,
    allowed_models: Sequence[str] | None,
) -> str:
    """Pick the cheap-but-strong model used to name a chat.

    The platform names chats with a dedicated small model rather than the user's
    chat model (which can be too weak to follow the titling instruction). The
    first supported model of the preference chain wins; ``conversation_model`` is
    the final safe fallback. ``allowed_models`` are the chat provider's models
    (the platform-wide list when it runs without a configured profile).
    """
    candidates = list(allowed_models) if allowed_models is not None else settings.model_list
    chain = (
        "gpt-oss-20b",
        "mistral-nemo",
        "qwen3.7-flash",
        settings.title_model,
        settings.default_model,
        conversation_model,
    )
    for model in chain:
        if model in candidates:
            return model
    return conversation_model


async def generate_title_from_message(
    content: str,
    settings: Settings,
    *,
    provider: ChatProvider | None = None,
    model: str | None = None,
    title_fn: Callable[[str], Awaitable[str]] | None = None,
    timeout_seconds: float | None = None,
    on_meter: Callable[[int, int, float], None] | None = None,
) -> str:
    """Ask the model for a short chat title, falling back to the first line.

    ``provider``/``model`` describe the same LLM path a normal chat request uses.
    ``title_fn`` is an injected dependency (``str -> str``) for tests and callers
    that already resolved a provider; it bypasses ``provider``. The call is
    bounded by ``timeout_seconds`` and never raises: on error, timeout or empty
    output the plain message-prefix title is returned. ``on_meter`` (if given)
    receives ``(input_tokens, output_tokens, cost_rub)`` of the LLM call so the
    caller can accrue this auxiliary spend into usage totals (BUG-025).
    """
    fallback = _title_from(content)
    effective_timeout = (
        timeout_seconds if timeout_seconds is not None else CHAT_TITLE_TIMEOUT_SECONDS
    )

    if title_fn is not None:
        return await _call_title_generator(fallback, title_fn, content, effective_timeout)

    if provider is None:
        return fallback
    target = model or settings.default_model

    async def _llm_title(text: str) -> str:
        result = await provider.complete(
            [ProviderMessage(role="user", content=CHAT_TITLE_PROMPT.format(content=text))],
            target,
        )
        if on_meter is not None:
            on_meter(result.input_tokens, result.output_tokens, float(result.cost_rub))
        return result.text

    return await _call_title_generator(fallback, _llm_title, content, effective_timeout)


async def _call_title_generator(
    fallback: str,
    title_fn: Callable[[str], Awaitable[str]],
    content: str,
    timeout_seconds: float,
) -> str:
    try:
        raw = await asyncio.wait_for(title_fn(content), timeout=timeout_seconds)
    except Exception:
        logger.warning("chat title generation failed; using fallback title", exc_info=True)
        return fallback
    cleaned = _clean_generated_title(raw)
    return cleaned if cleaned else fallback


def _clean_generated_title(text: object) -> str:
    """Trim quotes and trailing punctuation, drop leading greetings, enforce the
    length limit and reject titles that carry no subject. Returns "" when the
    result is unusable so the caller falls back to the message-prefix title."""
    if not isinstance(text, str):
        return ""
    value = text.strip()
    value = value.strip(_QUOTES)
    value = value.rstrip(_TRAILING_PUNCTUATION)
    value = " ".join(value.split())
    value = _strip_leading_greeting(value)
    value = value[:CHAT_TITLE_MAX_CHARS]
    value = _capitalize_first(" ".join(value.split()))
    if not _is_meaningful_title(value):
        return ""
    return value
