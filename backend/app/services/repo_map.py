"""Compact repository map for code-mode project chats.

Inspired by Aider's repo map, but deliberately lightweight and dependency-free:
it lists the project's code/config files and their top-level symbols (classes,
functions, exported consts, SQL tables, etc.) within a strict character budget.
When the user's request is known, files whose path/symbols match its terms are
ranked first (so a tight budget keeps the relevant files visible).
The model uses it as a navigation index and reads real files through tools.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.project import Project
from app.models.workspace import WorkspaceFile
from app.services.workspace import current_version_condition, resolve_file_path

REPO_MAP_HEADER = (
    "Карта файлов проекта (repo map: только пути и верхнеуровневые символы). "
    "Файлы проекта читай через read_lines/read_chat_file (read_file читает "
    "песочницу; после sandbox_import — и её файлы). Правка: edit_file или цикл "
    "sandbox_import → apply_diff → sandbox_export(overwrite=true); проверка: "
    "run_project_tests."
)

_CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".sql",
        ".sh",
        ".html",
        ".css",
        ".scss",
        ".rs",
        ".go",
        ".java",
        ".kt",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
    }
)
_MAX_FILES = 300
_MAX_FILE_BYTES = 200_000
_MAX_TOTAL_BYTES = 2_000_000
_MAX_SYMBOLS_PER_FILE = 10

_PY_SYMBOL_RE = re.compile(r"^(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)")
_JS_SYMBOL_RE = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?"
    r"(?:function|class|interface|type|enum|const|let|var)\s+([A-Za-z_$][\w$]*)"
)
_RS_SYMBOL_RE = re.compile(
    r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|mod|impl)\s+([A-Za-z_]\w*)"
)
_GO_SYMBOL_RE = re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?|type\s+)([A-Za-z_]\w*)")
_JAVA_SYMBOL_RE = re.compile(
    r"^(?:(?:public|private|protected|static|final|abstract|sealed)\s+)*"
    r"(?:class|interface|enum|record)\s+([A-Za-z_]\w*)"
)
_C_SYMBOL_RE = re.compile(
    r"^(?:(?:static|extern|inline|const|unsigned|signed|struct|class|enum)\s+)*"
    r"[A-Za-z_][\w:<>*& ]*\s+([A-Za-z_]\w*)\s*\("
)
_RUBY_SYMBOL_RE = re.compile(r"^(?:def|class|module)\s+([A-Za-z_]\w*)")
_PHP_SYMBOL_RE = re.compile(
    r"^(?:(?:public|private|protected|static|abstract|final)\s+)*function\s+([A-Za-z_]\w*)"
)
_SQL_SYMBOL_RE = re.compile(
    r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:table|view|index|function)\s+"
    r"(?:if\s+not\s+exists\s+)?([A-Za-z_][\w.]*)"
)
_SH_SYMBOL_RE = re.compile(r"^(?:function\s+)?([A-Za-z_]\w*)\s*\(\s*\)\s*\{?")

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё_$][\w$]*")
_CAMEL_RE = re.compile(r"(?<=[a-zа-я0-9])(?=[A-ZА-Я])")
_STOPWORDS = frozenset(
    {
        "и",
        "в",
        "во",
        "на",
        "с",
        "со",
        "по",
        "для",
        "как",
        "что",
        "это",
        "не",
        "из",
        "или",
        "а",
        "к",
        "о",
        "об",
        "от",
        "до",
        "за",
        "при",
        "же",
        "ли",
        "бы",
        "то",
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "into",
        "your",
        "use",
        "add",
        "fix",
        "make",
        "file",
        "files",
        "code",
    }
)


def extract_symbols(path: str, text: str) -> list[str]:
    """Extract top-level symbol names for common languages (best effort)."""
    ext = Path(path).suffix.lower()
    if ext in {".py", ".pyi"}:
        patterns = (_PY_SYMBOL_RE,)
    elif ext in {".js", ".jsx", ".ts", ".tsx"}:
        patterns = (_JS_SYMBOL_RE,)
    elif ext == ".rs":
        patterns = (_RS_SYMBOL_RE,)
    elif ext == ".go":
        patterns = (_GO_SYMBOL_RE,)
    elif ext in {".java", ".kt"}:
        patterns = (_JAVA_SYMBOL_RE,)
    elif ext in {".c", ".h", ".cpp", ".hpp"}:
        patterns = (_C_SYMBOL_RE,)
    elif ext == ".rb":
        patterns = (_RUBY_SYMBOL_RE,)
    elif ext == ".php":
        patterns = (_PHP_SYMBOL_RE,)
    elif ext == ".sql":
        patterns = (_SQL_SYMBOL_RE,)
    elif ext == ".sh":
        patterns = (_SH_SYMBOL_RE,)
    else:
        return []
    symbols: list[str] = []
    for line in text.splitlines():
        for pattern in patterns:
            match = pattern.match(line)
            if match:
                symbol = match.group(1)
                if symbol and symbol not in symbols:
                    symbols.append(symbol)
                break
        if len(symbols) >= _MAX_SYMBOLS_PER_FILE:
            break
    return symbols


def _tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in _WORD_RE.findall(text or ""):
        spaced = _CAMEL_RE.sub(" ", raw).lower()
        for part in re.split(r"[_\W]+", spaced):
            if len(part) >= 2 and part not in _STOPWORDS:
                tokens.add(part)
    return tokens


def _relevance(path: str, symbols: list[str], query_tokens: set[str]) -> int:
    if not query_tokens:
        return 0
    path_tokens = _tokens(path)
    symbol_tokens: set[str] = set()
    for symbol in symbols:
        symbol_tokens |= _tokens(symbol)
    exact = sum(1 for symbol in symbols if symbol.lower() in query_tokens)
    return len(query_tokens & path_tokens) * 3 + len(query_tokens & symbol_tokens) * 2 + exact * 2


def _read_rows(rows: list[WorkspaceFile], settings: Settings) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    total = 0
    for row in rows:
        ext = Path(row.name).suffix.lower()
        normalized = row.path.replace("\\", "/")
        if normalized.startswith(".synchro/"):
            continue
        if ext not in _CODE_EXTENSIONS or int(row.size_bytes or 0) > _MAX_FILE_BYTES:
            continue
        if total >= _MAX_TOTAL_BYTES:
            break
        try:
            data = resolve_file_path(settings, row).read_bytes()[:_MAX_FILE_BYTES]
        except OSError:
            continue
        total += len(data)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        result.append((row.path, text))
        if len(result) >= _MAX_FILES:
            break
    return result


async def build_repo_map(
    session: AsyncSession,
    settings: Settings,
    project: Project,
    *,
    max_chars: int = 2000,
    query: str = "",
) -> str:
    """Return a bounded repo map (header + one line per code file).

    Files whose path/symbols match ``query`` terms come first; ties are
    ordered by path for a stable, readable map.
    """
    if max_chars <= 0:
        return ""
    rows = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.user_id == project.user_id,
                WorkspaceFile.project_id == project.id,
                current_version_condition(),
                WorkspaceFile.name != ".keep",
            )
            .order_by(WorkspaceFile.path)
        )
    )
    files = await asyncio.to_thread(_read_rows, rows, settings)
    if not files:
        return ""
    query_tokens = _tokens(query)
    entries: list[tuple[int, str, str, int]] = []
    for path, text in files:
        symbols = extract_symbols(path, text)
        line_count = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        suffix = f": {', '.join(symbols)}" if symbols else ""
        line = f"- {path} ({line_count} стр.){suffix}"
        score = _relevance(path, symbols, query_tokens)
        entries.append((score, path, line, line_count))
    entries.sort(key=lambda item: (-item[0], item[1]))
    lines: list[str] = []
    used = len(REPO_MAP_HEADER)
    shown = 0
    for _score, _path, line, _line_count in entries:
        if used + len(line) + 1 > max_chars - 80:
            break
        lines.append(line)
        used += len(line) + 1
        shown += 1
    if not lines:
        return ""
    remaining = len(entries) - shown
    footer = f"… ещё {remaining} файлов (не показаны)" if remaining > 0 else ""
    body = "\n".join([REPO_MAP_HEADER, *lines] + ([footer] if footer else []))
    return body[:max_chars]


async def build_repo_map_context(
    session: AsyncSession,
    settings: Settings,
    conversation: object,
    query: str = "",
) -> str:
    """Repo map block for code-mode project chats; empty otherwise."""
    if not settings.repo_map_enabled:
        return ""
    project_id = getattr(conversation, "project_id", None)
    if project_id is None:
        return ""
    project = await session.get(Project, project_id)
    if project is None or project.user_id != getattr(conversation, "user_id", None):
        return ""
    if (project.mode or "files") != "code":
        return ""
    return await build_repo_map(
        session,
        settings,
        project,
        max_chars=settings.repo_map_chars,
        query=query,
    )
