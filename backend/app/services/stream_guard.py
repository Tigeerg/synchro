"""Guards for model streams that fall into visible repetition loops.

Some models (especially older or misconfigured ones) start repeating the same
sentence or line hundreds of times, flooding both the answer and the reasoning
stream. The guard keeps a bounded tail of the stream and detects only strong,
long periodic repetitions, so it is safe to run on every chunk.
"""

from __future__ import annotations

import re

# Break a loop only when the same unit repeats at least this many times *and*
# the repeated suffix is long enough not to be a normal stylistic repeat.
MIN_UNIT_CHARS = 4
MAX_UNIT_CHARS = 160
REQUIRED_REPEATS = 4
MIN_REPEATED_CHARS = 48
SCAN_CHARS = 2_400
CHECK_EVERY_CHARS = 12

_WHITESPACE = re.compile(r"\s+")


def _is_meaningful_unit(unit: str) -> bool:
    """Avoid triggering on separators, markdown rules or runs of one symbol.

    A long run such as ``"A" * 250`` or ``"аааааа..."`` is a single repeated
    character, not a looped phrase; require at least two distinct letters.
    """
    letters = {char.lower() for char in unit if char.isalpha()}
    return len(letters) >= 2


def _periodic_cut(text: str) -> int | None:
    length = len(text)
    max_unit = min(MAX_UNIT_CHARS, length // REQUIRED_REPEATS)
    for unit_len in range(MIN_UNIT_CHARS, max_unit + 1):
        unit = text[-unit_len:]
        if not _is_meaningful_unit(unit):
            continue
        if text[-2 * unit_len : -unit_len] != unit:
            continue
        if text[-3 * unit_len : -2 * unit_len] != unit:
            continue
        if text[-4 * unit_len : -3 * unit_len] != unit:
            continue
        if unit_len < 12 and unit_len * REQUIRED_REPEATS < MIN_REPEATED_CHARS:
            # Short units need 8 copies (e.g. "да-да-да..." only when long).
            if unit_len * 8 < MIN_REPEATED_CHARS or length < 8 * unit_len:
                continue
            if any(text[-copy * unit_len : -(copy - 1) * unit_len] != unit for copy in range(5, 9)):
                continue
        start = length - unit_len
        while start - unit_len >= 0 and text[start - unit_len : start] == unit:
            start -= unit_len
        # Keep one clean occurrence; everything from the second copy onwards is
        # the degenerate loop.
        return start + unit_len
    return None


def _line_repetition_cut(text: str) -> int | None:
    """Detect the same non-empty line repeated 4+ times consecutively."""
    lines: list[tuple[int, int, str]] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        stripped = raw.strip()
        if stripped:
            normalized = _WHITESPACE.sub(" ", stripped).lower()
            lines.append((offset, offset + len(raw), normalized))
        offset += len(raw)
    if len(lines) < REQUIRED_REPEATS:
        return None
    run_start = len(lines) - 1
    tail_norm = lines[-1][2]
    if len(tail_norm) < 4:
        return None
    while run_start > 0 and lines[run_start - 1][2] == tail_norm:
        run_start -= 1
    if len(lines) - run_start < REQUIRED_REPEATS:
        return None
    # Keep the first line of the run; cut from the second occurrence.
    return lines[run_start + 1][0]


def find_repetition_cut(text: str) -> int | None:
    """Return the character index where a degenerate repeated tail starts.

    ``None`` means the text looks normal. The returned index is always > 0 and
    points to the start of the repeated tail (right after the first copy).
    """
    if len(text) < 8:
        return None
    cut = _periodic_cut(text)
    if cut is not None and cut > 0:
        return cut
    cut = _line_repetition_cut(text)
    if cut is not None and cut > 0:
        return cut
    return None


class RepetitionGuard:
    """Feed streamed chunks; return False when a repetition loop is detected."""

    def __init__(self) -> None:
        self.text = ""
        self.cleaned_text = ""
        self.cut_index: int | None = None
        self._since_check = 0

    @property
    def triggered(self) -> bool:
        return self.cut_index is not None

    def feed(self, chunk: str) -> bool:
        if not chunk:
            return True
        self.text += chunk
        if self.triggered:
            return False
        self._since_check += len(chunk)
        if self._since_check < CHECK_EVERY_CHARS and len(self.text) < MIN_REPEATED_CHARS:
            return True
        self._since_check = 0
        scan = self.text[-SCAN_CHARS:]
        relative = find_repetition_cut(scan)
        if relative is None:
            return True
        self.cut_index = len(self.text) - len(scan) + relative
        self.cleaned_text = self.text[: self.cut_index]
        return False
