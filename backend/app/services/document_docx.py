"""Convert legacy binary ``.doc`` to ``.docx`` so the client can render it
faithfully with ``docx-preview`` (same layout path as native Word documents).

Unlike the older ``wvHtml`` route this keeps fonts, sizes, indents, tab stops
and tables exactly as Word lays them out. LibreOffice runs headless with a
throwaway profile so concurrent conversions never fight over a lock. The result
is a real ``.docx`` (not a PDF screenshot), so the browser draws the *document*
itself with ``docx-preview``.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

_TIMEOUT_SECONDS = 90


def legacy_doc_to_docx(path: Path) -> bytes | None:
    """Return ``.docx`` bytes for a legacy ``.doc`` file, or ``None`` on failure.

    Never raises: a missing converter or a broken file degrades to ``None`` so
    the caller can fall back to the text-only preview.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="doc-docx-") as tmp:
            work = Path(tmp)
            profile = work / "lo-profile"
            env = {
                "HOME": str(work),
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LANG": "C.UTF-8",
            }
            result = subprocess.run(
                [
                    "soffice",
                    "--headless",
                    "--norestore",
                    f"-env:UserInstallation=file://{profile}",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    str(work),
                    str(path),
                ],
                capture_output=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
                env=env,
            )
            docx_path = work / f"{path.stem}.docx"
            if result.returncode != 0 or not docx_path.is_file():
                return None
            data = docx_path.read_bytes()
            # PK zip magic confirms a real Open XML package.
            return data if data[:2] == b"PK" else None
    except (OSError, subprocess.SubprocessError):
        return None
