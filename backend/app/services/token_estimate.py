"""Language-aware deterministic token estimate shared by the agent core.

Provider tokenizers differ, but the old ``ceil(chars / 4)`` approximation was
too optimistic for Cyrillic text (about 2.5 chars/token) and punctuation-heavy
code, so compaction and the context indicator could undercount by 30–40%.
This pure helper keeps the estimate deterministic (no network), while weighting
character classes closer to real BPE tokenizers:
  * ASCII letters/digits ~4 chars/token (0.25);
  * Cyrillic letters ~2.5 chars/token (0.40);
  * CJK characters ~1 char/token (1.0);
  * whitespace is cheap (0.08 each), other punctuation/emoji ~0.35–0.50.
"""

from __future__ import annotations

import math


def estimate_tokens(text: str) -> int:
    """Return a deterministic, language-aware token estimate for ``text``."""
    if not text:
        return 0
    total = 0.0
    for char in text:
        code = ord(char)
        if char.isspace():
            total += 0.08
        elif code < 128:
            total += 0.25 if char.isalnum() else 0.35
        elif 0x0400 <= code <= 0x04FF:
            total += 0.40
        elif 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF or 0xAC00 <= code <= 0xD7AF:
            total += 1.0
        else:
            total += 0.50
    return max(1, math.ceil(total))
