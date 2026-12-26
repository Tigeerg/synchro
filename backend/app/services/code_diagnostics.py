"""Lightweight code diagnostics (LSP-like syntax checks) for Python/JSON.

The full LSP transport lives in desktop/lsp; on the server we can already catch
the most common post-edit failures without executing user code: compile Python
sources (``compile()`` checks syntax and semantic errors like ``return`` outside
a function) and parse JSON.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_PYTHON_EXTENSIONS = {".py", ".pyi"}


def diagnose_source(path: str, text: str) -> dict[str, Any]:
    """Return ``{path, supported, ok, diagnostics}`` for one file text."""
    ext = Path(path).suffix.lower()
    diagnostics: list[dict[str, Any]] = []
    if ext in _PYTHON_EXTENSIONS:
        try:
            compile(text, path or "<file>", "exec")
        except SyntaxError as exc:
            diagnostics.append(
                {
                    "line": int(exc.lineno or 1),
                    "column": int(exc.offset or 1),
                    "severity": "error",
                    "message": str(exc.msg or "синтаксическая ошибка"),
                }
            )
        return {
            "path": path,
            "supported": True,
            "ok": not diagnostics,
            "diagnostics": diagnostics,
        }
    if ext == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            diagnostics.append(
                {
                    "line": int(exc.lineno or 1),
                    "column": int(exc.colno or 1),
                    "severity": "error",
                    "message": str(exc.msg or "некорректный JSON"),
                }
            )
        return {
            "path": path,
            "supported": True,
            "ok": not diagnostics,
            "diagnostics": diagnostics,
        }
    return {"path": path, "supported": False, "ok": True, "diagnostics": []}


def diagnose_workspace_text(
    workspace: str,
    path: str,
    runner_url: str = "",
) -> dict[str, Any]:
    """Read a sandbox workspace file and run ``diagnose_source`` on it."""
    from app.services.code_sandbox import read_workspace_file

    result = read_workspace_file(workspace, path, runner_url=runner_url)
    if result.get("status") != "ok":
        return {
            "path": path,
            "supported": False,
            "ok": False,
            "diagnostics": [],
            "error": result.get("error") or "не удалось прочитать файл",
        }
    return diagnose_source(path, str(result.get("content") or ""))
