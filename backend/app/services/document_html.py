"""Convert legacy Office documents to HTML for faithful previews.

Old binary ``.doc`` is not readable by the browser (or by mammoth). ``wvHtml``
(wvWare) converts Word 6/95/97/2000/2003 documents to HTML and keeps tables and
basic layout, so the client can render a real preview instead of plain text.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

_TIMEOUT_SECONDS = 30


def legacy_doc_to_html(path: Path) -> str | None:
    """Return HTML for a legacy ``.doc`` file, or ``None`` when conversion fails.

    Runs ``wvHtml`` in a temporary directory with a hard timeout. Never raises:
    a missing converter or a broken file degrades to ``None``.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="doc-preview-") as tmp:
            out_path = Path(tmp) / "preview.html"
            result = subprocess.run(
                ["wvHtml", "--charset=utf-8", str(path), str(out_path)],
                capture_output=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
            if result.returncode != 0 or not out_path.is_file():
                return None
            html = out_path.read_text(encoding="utf-8", errors="replace")
            return html if html.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None
