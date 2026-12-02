"""The document extractor must run from any working directory (BUG-036).

Before the fix the child process was started with the server's cwd, so
``python -m app.services.document_extract`` failed whenever the server was not
started from ``backend/`` ("extraction process exited unexpectedly").
"""

from __future__ import annotations

from app.services.workspace_extract import _run_subprocess


async def test_subprocess_extracts_from_another_working_directory(
    app, tmp_path, monkeypatch
) -> None:
    settings = app.state.settings
    source = tmp_path / "note.txt"
    source.write_text("привет из другого каталога", encoding="utf-8")

    # Simulate a server started outside backend/ (e.g. the repository root).
    monkeypatch.chdir(tmp_path)

    result = _run_subprocess(source, settings, "note.txt")

    assert result.status == "ready", result.error
    assert "привет" in (result.text or "")


def test_extractor_backend_dir_points_at_the_app_package() -> None:
    from app.services.workspace_extract import _extractor_backend_dir

    backend_dir = _extractor_backend_dir()
    assert backend_dir is not None
    assert (backend_dir / "app" / "services" / "document_extract.py").is_file()
