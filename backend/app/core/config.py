from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_JWT_SECRET = "dev-only-change-me-please-32-characters"
MIN_JWT_SECRET_LENGTH = 32
MIN_JWT_SECRET_UNIQUE_CHARS = 16
MIN_JWT_SECRET_ENTROPY = 3.0
_KNOWN_SECRET_PREFIXES = ("replace-with", "change-me", "dev-only", "changeme", "secret")


def _read_app_version() -> str:
    """Read the repository VERSION file, falling back to a sane default."""
    for candidate in (
        Path(__file__).resolve().parents[2] / "VERSION",
        Path(__file__).resolve().parents[3] / "VERSION",
    ):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return "1.51.8"


def shannon_entropy(value: str) -> float:
    """Estimate per-character entropy in bits using the Shannon formula.

    Guards against low-diversity secrets such as "A"*32, which are long enough
    for the length check but trivially guessable.
    """
    length = len(value)
    if length == 0:
        return 0.0
    counts: dict[str, int] = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


DEFAULT_AI_BASE_URLS: dict[str, str] = {
    "gemini_direct": "https://generativelanguage.googleapis.com/v1beta",
    "anthropic_direct": "https://api.anthropic.com/v1",
}
_DIRECT_AI_PROVIDERS = frozenset(DEFAULT_AI_BASE_URLS)
_GEMINI_MODEL_PREFIXES = ("gemini-", "models/gemini-")
_ANTHROPIC_MODEL_PREFIXES = ("claude-", "anthropic/", "anthropic.claude-")

# Default context-window sizes (tokens) per model family (Step 2.6.8 / ??6.3 of
# context-management.md). Keys are prefixes so provider-specific variants (e.g.
# "deepseek-v4-flash-0731") are matched by the longest known prefix; unknown
# models fall back to Settings.default_context_window. The task bar uses these
# to show "how full is the context", so they are advisory, not exact provider
# limits ??? they reflect real product-scale model windows (DeepSeek V4 and
# Gemini support ~1M tokens; Anthropic Claude ~200K; the gpt-oss/qwen3/mistral
# families ~128K) so compaction and the indicator do not fire prematurely.
# A provider profile's `model_context_windows` can override these per exact
# model id (see resolve_context_window); the async conversation resolver then
# consults models.dev and only after that falls back to default_context_window.
DEFAULT_MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "deepseek-": 1_000_000,
    "gemini-": 1_000_000,
    "claude-": 200_000,
    "gpt-oss-": 131072,
    "qwen3-": 131072,
    "mistral-": 131072,
    # OpenRouter uses "provider/model" ids (e.g. "deepseek/deepseek-v4.1-flash");
    # the bare "deepseek-" prefix above does not match those, so add the
    # provider-prefixed variants too (longest-prefix match picks these).
    "deepseek/": 1_000_000,
    "google/": 1_000_000,
    "anthropic/": 200_000,
    "openai/": 131072,
    "qwen/": 131072,
    "mistralai/": 131072,
    "meta-llama/": 131072,
}

# Per-model MAX OUTPUT (generated) tokens -- a different knob from the context
# window. Reasoning tokens count toward this budget, so reasoning models need a
# larger output limit or they get truncated before emitting an answer. Mirrors
# OpenCode's per-model `limit.output`. Keys are exact ids or name prefixes (longest
# wins); unlisted models fall back to `ai_max_output_tokens`. Override with
# SYNCHRO_MODEL_OUTPUT_TOKENS (JSON map).
DEFAULT_MODEL_OUTPUT_TOKENS: dict[str, int] = {
    # models.dev values: DeepSeek-V4 families advertise 128k–384k output;
    # 131072 keeps reasoning from starving the final answer without asking for
    # the absolute maximum a provider may reject.
    "deepseek-": 131072,
    # Gemini counts reasoning tokens toward the output cap; 64k keeps a long
    # "thinking" pass from eating the final answer (the model itself allows it).
    "gemini-": 65536,
    "claude-": 16384,
    "gpt-oss-": 16384,
    "qwen3-": 16384,
    "mistral-": 16384,
    # OpenRouter "provider/model" ids (the bare prefixes above don't match them).
    # Reasoning families (deepseek/google) get a large cap so the final answer
    # is not truncated (the "размышление упёрлось в лимит" bug).
    "deepseek/": 131072,
    "google/": 65536,
    "anthropic/": 16384,
    "openai/": 16384,
    "qwen/": 16384,
    "mistralai/": 16384,
    "meta-llama/": 16384,
}


class Settings(BaseSettings):
    """Runtime configuration. Every value is read from SYNCHRO_* env variables."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SYNCHRO_", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    version: str = Field(default_factory=_read_app_version)

    # Product edition / feature-set seam (docs/step-3-design.md ??16???17).
    # `business` (default) enables everything (beta). DIY editions (community,
    # starter) expose only base skills and require the user's own provider keys;
    # the managed cloud box may use the server provider key behind quotas.
    edition: Literal["community", "starter", "business"] = "business"

    database_url: str = "sqlite+aiosqlite:///./synchro.db"
    database_echo: bool = False

    jwt_secret: SecretStr = SecretStr(DEFAULT_JWT_SECRET)
    jwt_issuer: str = "synchro"
    jwt_audience: str = "synchro-web"
    access_token_minutes: int = 30
    refresh_token_days: int = 30
    allow_registration: bool = False

    # Step 2.10.1: when True, registration is invite-only and every new account
    # must redeem a valid invite code (403 otherwise). Default False keeps
    # current deployments and tests working; the admin toggle ships later.
    invite_only: bool = False

    # Brute-force guard for the auth endpoints (in-memory, per process). Login is
    # keyed by (client IP, email); register and refresh by client IP alone.
    auth_rate_limit_attempts: int = 10
    auth_rate_limit_window_seconds: int = 300
    # Document viewer endpoints (/text, /download, /preview): per-client budget.
    # Generous for normal reading, but caps abuse (heavy extraction/download).
    doc_rate_limit_attempts: int = 120
    doc_rate_limit_window_seconds: int = 60
    # Per-user budget for fetch_url/research (H3): one attempt per tool call.
    fetch_rate_limit_requests: int = Field(default=30, ge=1, le=600)
    fetch_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)

    # Public base URL used to build OAuth redirect URIs.
    public_base_url: str = ""
    # Frontend origin that OAuth callbacks redirect the browser to. Falls back
    # to public_base_url when unset.
    frontend_base_url: str = ""
    # OAuth provider credentials. A provider is enabled only when both its
    # client id and client secret are set.
    oauth_yandex_client_id: str = ""
    oauth_yandex_client_secret: SecretStr | None = None
    oauth_mailru_client_id: str = ""
    oauth_mailru_client_secret: SecretStr | None = None
    oauth_google_client_id: str = ""
    oauth_google_client_secret: SecretStr | None = None
    # Master key for encrypting provider API keys at rest. Optional so a test
    # deployment can still run without one; endpoints that need to store or
    # read a real key return a clear error when it is missing.
    secrets_key: SecretStr | None = None
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Product default: "openai_compatible" works with AITunnel, OpenRouter,
    # Ollama, LM Studio and any other provider exposing /chat/completions.
    # "gemini_direct" and "anthropic_direct" call each vendor's native API.
    # "mock" is reserved for tests and local development only — it is never a
    # product default, so an unconfigured deployment fails loudly instead of
    # silently serving demo replies.
    ai_provider: Literal["mock", "openai_compatible", "gemini_direct", "anthropic_direct"] = (
        "openai_compatible"
    )
    ai_base_url: str = ""
    ai_api_key: SecretStr | None = None
    # RAG embeddings (Step 5.4a, 1.89.0): OpenAI-compatible POST
    # {base_url}/embeddings. Empty `embeddings_model` disables embeddings;
    # empty base URL falls back to `ai_base_url` and empty key to the AI key.
    embeddings_model: str = ""
    embeddings_base_url: str = ""
    embeddings_api_key: str = ""
    embeddings_dimensions: int = 1536
    embeddings_timeout_seconds: float = 30.0
    embeddings_batch_size: int = Field(default=32, ge=1, le=128)
    embeddings_max_texts: int = 256
    # RAG 5.5a: automatically add relevant document fragments + citation rule
    # to the chat system context.
    doc_retrieval_enabled: bool = True
    doc_retrieval_max_fragments: int = Field(default=4, ge=1, le=10)
    doc_retrieval_max_chars: int = Field(default=4000, ge=500, le=20000)
    # Model prices in RUB per 1M tokens: {"model": [input, output]}. Empty means 0.
    # NoDecode lets the validator accept an empty env value instead of failing in JSON.
    ai_prices: Annotated[dict[str, tuple[float, float]], NoDecode] = Field(default_factory=dict)
    # Multiplier charged above the provider's ACTUAL cost for usage that runs on
    # our own keys: platform-key (managed/trial) chat+images and our server
    # speech (TTS/STT). We charge ACTUAL x price_markup so we never go below
    # what a provider bills us. The default is 1.0 = NO markup (we bill exactly
    # the provider's cost); it can be raised via env SYNCHRO_PRICE_MARKUP when a
    # margin is wanted. Clamped to >= 1.0 so it can never undercharge.
    price_markup: float = 1.0
    # When True, for AITunnel hosts we read the provider's ACTUAL per-request
    # cost after a chat completion or image generation (GET /v1/aitunnel/requests/
    # {id}) and use it as the authoritative Message.cost_rub / ImageUsage.cost_rub,
    # overriding the token x price estimate. Best-effort: a lookup failure never
    # breaks the turn and the estimate is kept. Controlled by SYNCHRO_EXACT_PROVIDER_COST.
    exact_provider_cost: bool = True
    # Model context-window sizes in tokens, used to show how full the chat's
    # context is (Step 2.6.8). Keys are model names or name prefixes; exact keys
    # win, otherwise the longest matching prefix, otherwise default_context_window.
    # NoDecode lets the validator accept an empty env value like ai_prices.
    model_context_windows: Annotated[dict[str, int], NoDecode] = Field(
        default_factory=lambda: dict(DEFAULT_MODEL_CONTEXT_WINDOWS)
    )
    # Per-model max output (generated) tokens. Different from the context window
    # above: this caps reasoning + answer. Longest-prefix match; unlisted models
    # fall back to `ai_max_output_tokens`. Override via SYNCHRO_MODEL_OUTPUT_TOKENS.
    model_output_tokens: Annotated[dict[str, int], NoDecode] = Field(
        default_factory=lambda: dict(DEFAULT_MODEL_OUTPUT_TOKENS)
    )
    # Safe fallback context-window size for models not listed in
    # model_context_windows and unknown to models.dev. Kept at a conservative
    # 32768 on purpose: it must never exceed what an unknown provider model
    # actually accepts, because the one-shot "too long" recovery (compaction +
    # retry) is wasted spend. Known big-window families (deepseek/gemini ~1M,
    # claude ~200K) carry their real sizes in model_context_windows, so the
    # conservative default only applies after profile/global/models.dev missed.
    default_context_window: int = 32768
    # RUB exchange rate for OpenRouter catalog prices (idea 7.18): OpenRouter's
    # /models advertises `pricing.prompt/completion` in USD per token; converted
    # to RUB per 1M tokens at this rate (the rate the owner actually buys at).
    # NoDecode lets the validator accept an empty env value.
    openrouter_rub_per_usd: Annotated[float, NoDecode] = 90.0
    ai_request_timeout_seconds: float = 120.0
    # BUG-027: bound the wait for the FIRST stream event (reasoning or content)
    # so a stalled provider surfaces a clear error instead of an endless
    # "модель печатает ответ". Shorter than the full request timeout.
    ai_first_token_timeout_seconds: float = 120.0
    ai_max_output_tokens: int = 8192
    default_model: str = "gemini-3.8-flash"
    # Image generation (Idea 1.3): OpenAI-compatible POST /images/generations
    # through the same provider profile as chat. `image_models` lists the model
    # ids (per the catalog below) that we consider image-capable and offer in the
    # chat settings selector, sorted by per-image price. `default_image_model`
    # is used when a chat has not picked one explicitly; the chat's own
    # `conversations.image_model` always wins when set.
    #
    # Price convention for image models: `ai_prices[model]` is normally a
    # (input, output) tuple of RUB per 1M tokens, but for image-capable models
    # the FIRST element is treated as the RUB price for ONE generated image
    # (the second element is ignored). The /image-models endpoint surface this
    # value as `price_rub`; a model with no entry reports null.
    # NoDecode: accept a comma-separated env string OR a JSON list (the
    # `parse_model_id_lists` validator handles both). Without it pydantic-settings
    # tries json.loads() on a comma string and the app fails to start.
    image_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["gpt-image-1", "dall-e-3"]
    )
    default_image_model: str | None = None
    # Vision/multimodal models (BUG-010). Model ids that accept an image input
    # alongside text. When a model id below appears in a discovered catalog and
    # is a chat (selectable) model, it is marked text+image
    # (``inputs == ["text", "image"]``). This is a global convenience list; the
    # per-profile snapshot comes from the discovered catalog. A case-insensitive
    # substring heuristic (vision/-vl/omni/multimodal/qwen2-vl/minicpm-v) further
    # marks likely multimodal ids that are not configured here.
    vision_models: Annotated[list[str], NoDecode] = Field(default_factory=lambda: [])
    # Confirm-gated skills the owner explicitly trusts to run without asking
    # (e.g. git_commit in a sandboxed workspace). Empty by default: every
    # `confirm` skill waits for the UI approval. The server mints the handler's
    # `confirm` flag; the model cannot supply consent.
    # Routine workspace/sandbox/tracker actions run without a confirmation
    # dialog; destructive, external (SSH/git) and paid actions stay confirm-gated.
    # An explicit project/chat "ask" or "deny" rule still overrides this list.
    auto_approve_skills: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "run_python",
            "write_file",
            "edit_file",
            "apply_diff",
            "doc_edit",
            "spreadsheet_edit",
            "create_task",
            "update_task",
            "complete_task",
            "create_event",
            "update_event",
            "create_note",
            "update_note",
        ]
    )
    # A pending tool claimed as `executing` longer than this is treated as
    # `unknown` (the server may have crashed mid-action). It is never retried
    # automatically: the external command might already have run. Must exceed
    # the longest tool timeout.
    pending_tool_stale_seconds: int = Field(default=1800, ge=1)
    # Maximum rows returned by the pending-tools list endpoint.
    pending_tool_list_limit: int = Field(default=100, ge=1, le=200)
    # C3: TTL of a "remember for this turn" allow rule stored after approving a
    # confirm action (minutes, 1..240).
    confirm_temp_allow_minutes: int = Field(default=30, ge=1, le=240)
    # Agent execution journal (Stage 1.1, draft contract
    # docs/06-contracts/agent-execution-core-design.md). Off by default: without
    # it the chat behaves exactly as before. When on, the tool loop records runs,
    # steps and tool calls, and the model gets structured history instead of the
    # old bounded tool_runs excerpt.
    agent_journal_enabled: bool = False
    # How many recent tool calls the journal feeds back to the model.
    agent_journal_context_calls: int = Field(default=8, ge=1, le=50)
    # Max characters of one tool call's arguments/results in the model context.
    agent_journal_preview_chars: int = Field(default=2000, ge=200, le=20000)
    # Tool output longer than this is stored in agent_tool_results by reference.
    agent_journal_result_chars: int = Field(default=6000, ge=500, le=200_000)
    # Durable incoming queue (Stage 2.1). Off by default; requires the journal so
    # runs can be observed. When on, `POST /conversations/{id}/turns` accepts a
    # message and a background executor runs it independent of the HTTP request.
    agent_message_queue_enabled: bool = False
    agent_queue_poll_seconds: float = Field(default=1.0, ge=0.1, le=60.0)
    # A claimed item older than this belongs to a dead executor and is requeued.
    agent_queue_stale_seconds: int = Field(default=900, ge=30)
    agent_queue_max_attempts: int = Field(default=2, ge=1, le=10)
    # Scheduled / repeating prompts (Stage 7, automations). Off by default and
    # requires the durable queue: a due prompt is enqueued as a normal turn so it
    # runs even with no browser open. `created_by` records who made it.
    automation_enabled: bool = False
    automation_poll_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    automation_batch_size: int = Field(default=20, ge=1, le=100)
    # Project workspace (A2, docs/06-contracts/project-workspace-design.md): the
    # four-section project page (overview/plan/materials/team). Off by default.
    project_workspace_enabled: bool = False
    # Optional model routing: when a chat's model is the literal "auto" (and
    # routing is enabled), routing.classify_task picks the strong model for
    # research/plan/long/attachment/code requests and the cheap one otherwise.
    # Off by default; explicit chat models never change.
    auto_routing: bool = False
    routing_cheap_model: str = ""
    routing_strong_model: str = ""
    # A message longer than this many characters is classified as "long".
    routing_long_chars: int = Field(default=1500, ge=100)
    # Server-side answer quality rules (stage 10a): a short instruction against
    # formulaic openings, filler and invented facts is appended to every turn.
    # On by default; disable to save context tokens.
    answer_quality_hint: bool = True
    # Model for the per-chat second-pass answer critic (stage 10b). Empty uses
    # the model that produced the answer.
    critic_model: str = ""
    # Auto answer check (stage 10b): off by default for OpenCode-like one-pass
    # answers. The explicit per-chat critic_mode toggle and the manual "Проверить
    # ответ" action still run the critic; set SYNCHRO_ANSWER_CRITIC_AUTO=true to
    # review every long answer automatically.
    answer_critic_auto: bool = False
    answer_critic_auto_min_chars: int = Field(default=800, ge=100, le=20000)
    # Built-in hook (v1): run the workspace tests before git_commit and block the
    # commit if they fail. Off by default.
    hooks_tests_before_commit: bool = False
    # Cheap but strong model used only to auto-name chats. It is preferred when
    # the conversation's provider supports it; otherwise the platform falls back
    # to a chain of cheap titling models and finally to the chat's own model.
    title_model: str = "gpt-oss-20b"
    # Optional model for the background "file analyst" that summarises uploaded
    # documents. Empty means the chat provider profile's default model (a
    # stronger model than title_model).
    file_summary_model: str = ""
    available_models: str = (
        "gemini-3.8-flash,gemini-3.1-pro-preview,deepseek-v4-pro,deepseek-v4-flash"
    )

    memory_recent_messages: int = 12
    memory_summarize_after: int = 8
    memory_auto_summary: bool = True
    # Durable user/project memory outside Flow (2.7.26): bounded system block
    # from manually saved facts/preferences and background auto-extraction.
    memory_context_enabled: bool = True
    memory_context_chars: int = 1500
    memory_auto_extract: bool = True
    memory_model: str = ""
    memory_max_items: int = 100
    max_message_chars: int = 100_000

    # Tool-call loop bounds (Step 2.2.3, "??????????????????????????" research mode). The
    # default max_tool_rounds caps how many tool rounds a normal chat may use;
    # research chats (conversations.research_mode) get the higher
    # research_max_tool_rounds so the assistant can run several web searches.
    max_tool_rounds: int = 200
    research_max_tool_rounds: int = 250
    # Per-turn economy guards enforced by the server (not just prompt rules):
    # the model cannot spend more than these limits in one answer. The token
    # budget counts cumulative input+output across tool rounds, so a reasoning
    # model with a large context exhausts 120k after just two rounds (budget
    # cutoffs in BR-0028..31 / BR-0033/0034); 400k keeps multi-step turns
    # usable while still bounding cost.
    agent_turn_max_tokens: int = Field(default=400_000, ge=1_000)
    agent_turn_max_cost_rub: float = Field(default=30.0, ge=0.0)
    agent_max_tool_calls_per_turn: int = Field(default=80, ge=1, le=1_000)
    agent_max_subagents_per_turn: int = Field(default=2, ge=0, le=10)
    # Model used by the explicit "improve answer / improve skills" trace analysis.
    agent_tuning_model: str = ""

    # Periodic safe cleanup of Flow chat memory (BUG-005, variant A). A background
    # task started in the FastAPI lifespan walks every FLOW chat and calls the
    # existing compress_flow_if_needed, so raw messages beyond the window are
    # pruned even when the user stops writing. Disabling it, or a provider that
    # fails mid-pass, never destroys history (that rule lives in
    # compress_flow_if_needed itself).
    flow_cleanup_enabled: bool = True
    # Seconds between cleanup passes (once per day by default).
    flow_cleanup_interval_seconds: int = 86400
    # Startup back-off so a fresh process does not hammer the DB/providers.
    flow_cleanup_initial_delay_seconds: int = 300

    # Context compaction (Step 2.7.4, OpenCode-style). When a standard chat's
    # estimated context fills the model window, older messages are folded into a
    # structured summary (kept in `conversation.summary`) instead of lossy fall-off,
    # so long chats neither fail with "too long" nor silently lose history.
    compaction_auto: bool = True
    # Recent messages kept verbatim next to the summary (token-units).
    compaction_keep_tokens: int = 15000
    # Fraction of the model window kept free as a buffer; not below the absolute
    # floor, to reserve room for the reply and avoid expensive "too long" retries.
    context_buffer_ratio: float = 0.15
    context_buffer_min_tokens: int = 16000
    # Optional cheaper model for the compaction summarizer; the chat's own model
    # is used when unset or not resolvable.
    compaction_model: str | None = None

    # Total per-request character budget for extracted text of attached project
    # files injected into the system context (Step 2.7.2). Exceeding it truncates
    # the block with the "???????????????????" marker.
    attachment_context_chars: int = 20_000

    # Character budget for a project's free-form rules (projects.instructions)
    # injected into a project chat's system context (Step 2.7.2). Also the hard
    # validation limit at the API boundary (422 when exceeded).
    project_rules_chars: int = 8_000

    # Compact repository map for code-mode project chats (paths + top-level
    # symbols). Injected into system context up to repo_map_chars characters.
    repo_map_enabled: bool = True
    repo_map_chars: int = 2_000

    # Project workspace (files) storage.
    workspace_dir: str = "./workspace"
    workspace_max_file_bytes: int = 25 * 1024 * 1024  # 25 MB per file
    workspace_max_project_bytes: int = 200 * 1024 * 1024  # 200 MB per project
    workspace_max_files_per_project: int = 200

    # Server-side diagram export (BUG-022). Rendered PNG/PDF live in a hidden
    # cache directory (never in the workspace, never backed up, never counted
    # against quotas) and are swept opportunistically after the TTL. compose
    # maps it to /data/exports (writable by appuser).
    export_cache_dir: str = "./exports"
    export_cache_ttl_hours: int = 24
    export_default_scale: float = 2.0
    export_max_svg_bytes: int = 5 * 1024 * 1024  # 5 MB source cap

    # Document/archive text extraction (Step 2.7.3). Named defaults match the
    # frozen contract; the rlimit-only values tune the isolated subprocess on
    # POSIX and are intentionally large (best-effort guards, not sizing knobs).
    extract_timeout: float = 30.0
    extract_max_chars: int = 200_000
    archive_max_files: int = 100
    archive_max_bytes: int = 104_857_600
    archive_max_ratio: float = 100.0
    extract_mem_limit: int = 2 * 1024 * 1024 * 1024  # 2 GiB address space
    extract_fsize_limit: int = 2 * 1024 * 1024 * 1024  # 2 GiB max written file
    # Cloud hardening H1: shared parser worker limiter (spreadsheet/document/
    # extraction) and a separate address-space cap for sheet/document workers.
    parser_max_concurrency: int = Field(default=2, ge=1, le=16)
    parser_queue_timeout_seconds: float = Field(default=10.0, ge=1.0, le=120.0)
    parser_mem_limit: int = 768 * 1024 * 1024  # 768 MiB address space

    # Agent code sandbox (Step 3.2). When sandbox_url is set (compose sets it to
    # the isolated runner container), run_python executes code there over HTTP;
    # otherwise it falls back to the in-process isolated subprocess (dev/tests).
    sandbox_url: str = ""
    # Read-only Playwright renderer service (stage 11). Empty disables the
    # browser_read skill; compose sets it to http://browser:8100.
    browser_url: str = ""
    browser_timeout_seconds: int = Field(default=20, ge=5, le=60)
    # Isolated parser service (stage 12b, H2a/H2b). When empty, sheet/document
    # parsing and text extraction use local isolated subprocesses in backend.
    parser_url: str = ""

    # Server diagnostics (Step 2.11). The diagnostics_dir points at the read-only
    # directory filled by scripts/diagnostics_snapshot.py; in Docker it is mounted
    # as /data/diagnostics. A snapshot older than diagnostics_stale_seconds is
    # reported as stale in the API and the UI.
    diagnostics_dir: str = "./diagnostics"
    diagnostics_stale_seconds: int = 120

    # Bug reports (Step 2.11.1). Artifacts (report.md/context.json/logs.txt/
    # screenshots) live in this directory, never in git; retention is 30 days.
    bug_reports_dir: str = "./bug_reports"

    # Account export/import (Step 2.9). import_max_bytes caps the size of the
    # uploaded .synchro archive; larger uploads are rejected with 413.
    import_max_bytes: int = 500 * 1024 * 1024  # 500 MB

    # Server-side Piper speech synthesis (Russian). Piper runs as a subprocess
    # with an ONNX voice shipped in the image, so there are no Python deps and
    # no external TTS network calls at runtime.
    tts_enabled: bool = True
    # Master switch for server-side Piper. When False, Piper is disabled entirely
    # (it no longer consumes CPU/RAM on the host); the only server voice available
    # to an authorized owner is then Yandex SpeechKit.
    tts_piper_enabled: bool = True
    tts_max_chars: int = 2000
    tts_timeout_seconds: float = 30.0
    tts_piper_path: str = "/opt/piper/piper"
    tts_voices_dir: str = "/opt/piper/voices"
    tts_default_voice: str = "ru_RU-dmitri-medium"

    # Speech synthesis providers. "piper" runs the local ONNX subprocess with no
    # network; "yandex" despatches to Yandex SpeechKit by API key when configured.
    # Voices may override the default per-request with the "yandex:" prefix.
    tts_provider: Literal["piper", "yandex"] = "piper"
    yandex_tts_api_key: SecretStr | None = None
    yandex_tts_folder_id: str | None = None
    yandex_tts_voice: str = "ermil"
    yandex_tts_lang: str = "ru-RU"
    yandex_tts_format: Literal["mp3", "oggopus", "lpcm"] = "mp3"
    yandex_tts_endpoint: str = "https://tts.api.cloud.yandex.net/speech/v1/tts:synthesize"
    # Web search tool (model function calling). Provider-pluggable, mirroring how
    # OpenCode does it: "firecrawl" uses Firecrawl Search API v2 (works without
    # a key on the starter tier; FIRECRAWL_API_KEY raises rate limits);
    # "searxng" uses a self-hosted meta-search container; "yandex" uses Yandex
    # Search API v2 (billed per request); "none" disables the tool.
    web_search_enabled: bool = True
    web_search_provider: Literal["firecrawl", "searxng", "yandex", "none"] = "firecrawl"
    web_search_max_results: int = 8
    web_search_timeout_seconds: float = 20.0
    # Enrich the top results of SearXNG/fallback searches with readable page
    # text (like OpenCode's websearch): 0 disables, 2-3 pages is the sweet spot.
    web_search_enrich_pages: int = Field(default=3, ge=0, le=5)
    web_search_enrich_chars: int = Field(default=900, ge=100, le=3000)
    web_search_enrich_timeout_seconds: float = 8.0
    # Firecrawl Search API v2. The key is optional: anonymous requests work on
    # the starter limits, a key raises limits.
    firecrawl_api_key: SecretStr | None = None
    firecrawl_search_endpoint: str = "https://api.firecrawl.dev/v2/search"
    # Self-hosted SearXNG JSON API base URL (internal Docker network).
    searxng_url: str = "http://searxng:8080"
    # Comma-separated SearXNG engine filter. From the server's IP almost every
    # upstream engine is captcha-blocked; Google CSE is the one reliable engine.
    # Empty string falls back to all enabled engines of the SearXNG instance.
    searxng_engines: str = "google cse"
    # Client-side search fallback: when the server search chain fails, ask a
    # connected browser/desktop client to search from the user's IP (keyless
    # Parallel/Exa MCP). Disabled per-server if needed.
    client_search_enabled: bool = True
    client_search_timeout_seconds: float = 15.0
    # Yandex Search API v2 fallback; credentials default to the SpeechKit
    # key/folder when dedicated ones are unset.
    yandex_search_api_key: SecretStr | None = None
    yandex_search_folder_id: str | None = None
    yandex_search_endpoint: str = "https://searchapi.api.cloud.yandex.net/v2/web/search"
    # Server-side speech recognition (STT) fallback for browsers without the Web
    # Speech API (e.g. Opera). Uses Yandex SpeechKit short-audio recognition,
    # billed by Yandex Cloud; credentials default to the SpeechKit key/folder.
    stt_enabled: bool = True
    stt_sample_rate: int = 16000
    stt_max_bytes: int = 1_000_000  # Yandex short-audio limit ~1 MB / 30 s
    # Async long-recording STT (Step 3.1). Uploads larger than
    # stt_tasks_max_bytes are rejected as `failed` tasks (memory bound), and
    # stt_tasks_max_concurrent caps how many long recognitions may run in the
    # background simultaneously so several of them cannot overwhelm the server.
    stt_tasks_max_bytes: int = 50_000_000  # 50 MB total upload
    stt_tasks_max_concurrent: int = 2
    yandex_stt_lang: str = "ru-RU"
    yandex_stt_endpoint: str = "https://stt.api.cloud.yandex.net/speech/v1/stt:recognize"
    # Yandex SpeechKit short-audio recognition price, RUB per minute of audio
    # (incl. VAT). Used only to meter how much of the owner's budget a user's
    # speech recognition consumes; billing still happens in Yandex Cloud. When
    # left 0 (no price configured) STT spend is still recorded with cost 0.
    yandex_stt_price_per_minute: float = 0.61
    # Yandex SpeechKit API v1 price, RUB per 1M characters (incl. VAT). Used only
    # to meter how much of the owner's budget a user's synthesis consumes; billing
    # still happens in Yandex Cloud.
    yandex_tts_price_per_million: float = 183.05

    @property
    def yandex_tts_enabled(self) -> bool:
        """True only when a Yandex API key and folder id are both configured."""
        return bool(
            self.yandex_tts_api_key is not None
            and self.yandex_tts_api_key.get_secret_value()
            and self.yandex_tts_folder_id
        )

    @property
    def yandex_search_credentials(self) -> tuple[str, str]:
        """(api_key, folder_id) for web search; falls back to SpeechKit creds."""
        key = ""
        if self.yandex_search_api_key is not None:
            key = self.yandex_search_api_key.get_secret_value().strip()
        if not key and self.yandex_tts_api_key is not None:
            key = self.yandex_tts_api_key.get_secret_value().strip()
        folder = (self.yandex_search_folder_id or self.yandex_tts_folder_id or "").strip()
        return key, folder

    @property
    def web_search_ready(self) -> bool:
        """True when web search is enabled and the selected provider is usable."""
        if not self.web_search_enabled or self.web_search_provider == "none":
            return False
        if self.web_search_provider == "firecrawl":
            return bool(self.firecrawl_search_endpoint.strip())
        if self.web_search_provider == "searxng":
            return bool(self.searxng_url.strip())
        key, folder = self.yandex_search_credentials
        return bool(key) and bool(folder)

    @property
    def browser_ready(self) -> bool:
        """True when the isolated browser renderer service URL is configured."""
        return bool((self.browser_url or "").strip())

    @property
    def parser_ready(self) -> bool:
        """True when the isolated parser service URL is configured."""
        return bool((self.parser_url or "").strip())

    @property
    def stt_ready(self) -> bool:
        """True when server-side speech recognition is enabled and configured."""
        if not self.stt_enabled:
            return False
        key, folder = self.yandex_search_credentials
        return bool(key) and bool(folder)

    @field_validator("price_markup")
    @classmethod
    def clamp_price_markup(cls, value: float) -> float:
        """Never allow a markup below 1.0 (that would undercharge and lose money)."""
        return max(1.0, float(value))

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("ai_base_url", "embeddings_base_url")
    @classmethod
    def normalize_ai_base_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("ai_prices", mode="before")
    @classmethod
    def parse_ai_prices(cls, value: object) -> object:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    'SYNCHRO_AI_PRICES must be JSON like {"model": [input, output]}'
                ) from exc
        return value

    @field_validator("image_models", "vision_models", "auto_approve_skills", mode="before")
    @classmethod
    def parse_model_id_lists(cls, value: object) -> object:
        """Accept a comma-separated env string or a JSON list of ids/skills."""
        if value in (None, ""):
            return []
        if isinstance(value, str):
            trimmed = value.strip()
            if trimmed.startswith("["):
                try:
                    parsed = json.loads(trimmed)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if str(item).strip()]
                except json.JSONDecodeError:
                    pass
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("model_context_windows", mode="before")
    @classmethod
    def parse_model_context_windows(cls, value: object) -> object:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    'SYNCHRO_MODEL_CONTEXT_WINDOWS must be JSON like {"model": 131072}'
                ) from exc
        return value

    @field_validator("model_output_tokens", mode="before")
    @classmethod
    def parse_model_output_tokens(cls, value: object) -> object:
        # Empty/unset keeps the per-family defaults (unlike context windows, where
        # empty means "no overrides"): the output map carries the reasoning-model
        # headroom and must not silently vanish.
        if value in (None, ""):
            return dict(DEFAULT_MODEL_OUTPUT_TOKENS)
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    'SYNCHRO_MODEL_OUTPUT_TOKENS must be JSON like {"deepseek-": 32768}'
                ) from exc
            return parsed if parsed else dict(DEFAULT_MODEL_OUTPUT_TOKENS)
        return value

    @property
    def model_list(self) -> list[str]:
        models = [item.strip() for item in self.available_models.split(",") if item.strip()]
        if self.default_model not in models:
            models.insert(0, self.default_model)
        return models

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def allowed_skill_tiers(self) -> frozenset[str]:
        """Skill tiers enabled by the edition. `business` = base + specialized."""
        if self.edition == "business":
            return frozenset({"base", "pro"})
        return frozenset({"base"})

    @property
    def enforce_quota(self) -> bool:
        """Monthly quotas apply to the managed cloud box, not to DIY/BYOK runs."""
        return self.edition == "business"

    @property
    def allow_server_provider(self) -> bool:
        """Whether the server provider key may be used without a user profile.

        DIY editions (community/starter) require the user's own provider keys
        (BYOK); only the managed cloud box may fall back to the server key.
        """
        return self.edition == "business"

    def validate_for_startup(self) -> None:
        if self.is_production:
            secret = self.jwt_secret.get_secret_value().strip()
            unique_chars = len(set(secret))
            if (
                len(secret) < MIN_JWT_SECRET_LENGTH
                or unique_chars < MIN_JWT_SECRET_UNIQUE_CHARS
                or shannon_entropy(secret) < MIN_JWT_SECRET_ENTROPY
                or secret.lower().startswith(_KNOWN_SECRET_PREFIXES)
            ):
                raise RuntimeError(
                    "SYNCHRO_JWT_SECRET must be a random, high-entropy value of at least "
                    f"{MIN_JWT_SECRET_LENGTH} characters in production"
                )
        if self.ai_provider == "openai_compatible" and not self.ai_base_url:
            raise RuntimeError(
                "SYNCHRO_AI_BASE_URL is required when AI provider is openai_compatible"
            )
        if self.ai_provider in _DIRECT_AI_PROVIDERS and not self.ai_api_key_value:
            raise RuntimeError(
                f"SYNCHRO_AI_API_KEY is required when AI provider is {self.ai_provider}"
            )
        if self.ai_provider == "gemini_direct" and not self.default_model.startswith(
            _GEMINI_MODEL_PREFIXES
        ):
            raise RuntimeError(
                "SYNCHRO_DEFAULT_MODEL must be a Gemini model id "
                "(gemini-... or models/gemini-...) when AI provider is gemini_direct"
            )
        if self.ai_provider == "anthropic_direct" and not self.default_model.startswith(
            _ANTHROPIC_MODEL_PREFIXES
        ):
            raise RuntimeError(
                "SYNCHRO_DEFAULT_MODEL must be an Anthropic model id "
                "(claude-...) when AI provider is anthropic_direct"
            )

    @property
    def resolved_ai_base_url(self) -> str:
        """Explicit base URL wins; direct providers fall back to the vendor default."""
        return self.ai_base_url or DEFAULT_AI_BASE_URLS.get(self.ai_provider, "")

    @property
    def ai_api_key_value(self) -> str:
        if self.ai_api_key is None:
            return ""
        return self.ai_api_key.get_secret_value().strip()

    def oauth_client_id(self, provider: str) -> str:
        value = getattr(self, f"oauth_{provider}_client_id", "")
        return str(value)

    def oauth_client_secret_value(self, provider: str) -> str:
        secret = getattr(self, f"oauth_{provider}_client_secret", None)
        if isinstance(secret, SecretStr) and secret.get_secret_value():
            return secret.get_secret_value()
        return ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _positive_context_window(value: object) -> int | None:
    """Return a usable (positive integer) token window, or None."""
    if isinstance(value, bool):
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def configured_context_window_for_model(settings: Settings, model: str) -> int | None:
    """Global configured window for ``model`` (exact → longest prefix), or None.

    Non-positive/invalid entries are ignored so a misconfiguration falls through
    to the next source instead of producing a zero-token window.
    """
    windows = settings.model_context_windows or {}
    exact = _positive_context_window(windows.get(model))
    if exact is not None:
        return exact
    for prefix, size in sorted(windows.items(), key=lambda item: len(item[0]), reverse=True):
        if prefix and model.startswith(prefix):
            value = _positive_context_window(size)
            if value is not None:
                return value
    return None


def profile_context_window_for_model(profile: object | None, model: str) -> int | None:
    """Exact window from a provider profile, or None when not configured."""
    if profile is None:
        return None
    windows = getattr(profile, "model_context_windows", None)
    if not isinstance(windows, dict):
        return None
    return _positive_context_window(windows.get(model))


def resolve_configured_context_window(
    settings: Settings, profile: object | None, model: str
) -> int | None:
    """Configured window from profile or global settings, or None for fallback.

    Priority: exact provider-profile entry → global exact → global longest prefix.
    Returns ``None`` when neither source knows the model, so callers can consult
    models.dev before falling back to ``default_context_window``.
    """
    profile_value = profile_context_window_for_model(profile, model)
    if profile_value is not None:
        return profile_value
    return configured_context_window_for_model(settings, model)


def context_window_for_model(settings: Settings, model: str) -> int:
    """Resolve a model's advisory context-window size in tokens.

    An exact model key wins; otherwise the longest known name prefix that the
    model starts with (so variants like "deepseek-v4-flash-0731" are matched);
    otherwise the safe ``default_context_window``.
    """
    value = configured_context_window_for_model(settings, model)
    return value if value is not None else settings.default_context_window


def output_tokens_for_model(settings: Settings, model: str) -> int:
    """Resolve a model's max OUTPUT (generated) tokens.

    Mirrors OpenCode's per-model ``limit.output``: an exact key wins, else the
    longest matching prefix; unlisted models fall back to ``ai_max_output_tokens``.
    Reasoning tokens count toward this cap, so reasoning families carry a larger
    value in ``model_output_tokens`` than the global default.
    """
    limits = settings.model_output_tokens
    if model in limits:
        return limits[model]
    for prefix, size in sorted(limits.items(), key=lambda item: len(item[0]), reverse=True):
        if model.startswith(prefix):
            return size
    return settings.ai_max_output_tokens


def resolve_context_window(settings: Settings, profile: object | None, model: str) -> int:
    """Resolve a model's advisory context-window size, profile-aware.

    Priority (Step 2.6.8 / context-management.md §6.3):
    1. an exact model id in the provider profile's ``model_context_windows``;
    2. an exact model id in the global ``model_context_windows``;
    3. the longest known name prefix the model starts with;
    4. the safe ``default_context_window`` fallback.

    ``profile`` is the resolved provider profile (or ``None``). It is duck-typed
    via ``model_context_windows`` so this core helper does not import ORM models
    (avoiding a config -> models dependency cycle). The async models.dev step
    between global config and the default lives in
    ``services.context_window.resolve_conversation_context_limit``.
    """
    value = resolve_configured_context_window(settings, profile, model)
    return value if value is not None else settings.default_context_window
