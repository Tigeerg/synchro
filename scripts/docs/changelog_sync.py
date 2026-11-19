"""Keep ``frontend/public/changelog.md`` in sync with the repo ``CHANGELOG.md``.

The web image is built from the ``frontend/`` directory only, so it cannot read
the repo-root ``CHANGELOG.md``; the ``/changelog`` page fetches the static
``public/changelog.md``. Run this script to copy the changelog, or pass
``--check`` in CI to fail when the two files drift.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "CHANGELOG.md"
TARGET = ROOT / "frontend" / "public" / "changelog.md"


def main() -> int:
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_bytes() != SOURCE.read_bytes():
            print(
                "frontend/public/changelog.md is out of sync with CHANGELOG.md; "
                "run `python scripts/docs/changelog_sync.py`"
            )
            return 1
        print("frontend/public/changelog.md is in sync with CHANGELOG.md")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(SOURCE.read_bytes())
    print(f"copied {SOURCE} -> {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
