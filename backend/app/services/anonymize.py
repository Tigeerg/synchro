"""Input anonymization: redact secrets and personal data before external models.

Every matched value is replaced by an index placeholder such as ``[EMAIL_1]``.
The original values are never logged, returned or stored outside the extraction
path. This module is pure: no I/O, no network, no assumptions about callers.
"""

from __future__ import annotations

import re

# Public policy names; "pii" is the platform default until a per-project choice
# exists (see docs/step-2.7.3-design.md section 7).
Policy = str
DEFAULT_POLICY: Policy = "pii"
_POLICIES = frozenset(("secrets", "pii", "strict"))

# Type stamp used in placeholders; distinct from the policy, matches the frozen
# contract placeholders.
# Bounded quantifiers matter here: an unbounded local/domain part is quadratic
# on long unbroken tokens (e.g. extracted RTF/DOCX runs without spaces) and can
# block the single backend event loop for minutes. RFC lengths cap local/domain
# parts; the lookbehind keeps matches from starting inside a longer token.
_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}"
)
_PHONE = re.compile(r"(?<!\d)(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)")
_CARD = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PASSPORT = re.compile(r"(?<!\d)\d{4}\s\d{6}(?!\d)")
_SNILS = re.compile(r"(?<!\d)\d{3}-\d{3}-\d{3}\s\d{2}(?!\d)")
_INN = re.compile(r"(?<!\d)(?:\d{10}|\d{12})(?!\d)")
# Strict policy only: long digit runs that no other detector claimed.
_LONG_DIGITS = re.compile(r"(?<!\d)\d{9,}(?!\d)")

# Standalone secret tokens (API keys, private keys). Each matched as a whole.
_SECRET_TOKENS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),  # AWS access key id
    re.compile(r"ghp_[A-Za-z0-9]{36}"),  # GitHub personal access token
    re.compile(r"(?i)AIza[0-9A-Za-z\-_]{35}"),  # Google API key
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        re.S,
    ),
]
# ``label: value`` pairs where only the value is redacted and the label stays.
# Values of any length are masked (``{8,}`` let short secrets through); an empty
# value is left alone so ``password=`` is not spuriously flagged.
_KEY_VALUE = re.compile(
    r"(?i)((?:api[_-]?key|secret|token|passwd|password|pwd|key)\b\s*[:=]\s*[\"']?)([\w\-./=+]+)"
)

_KEYWORD = "SECRET"

# Order matters: the most specific detectors run first so their values become
# placeholders (which no later pattern matches).
_PII_DETECTORS = [
    ("EMAIL", _EMAIL),
    ("PHONE", _PHONE),
    ("CARD", _CARD),
    ("PASSPORT", _PASSPORT),
    ("SNILS", _SNILS),
    ("INN", _INN),
]


def _redact_patterns(
    text: str, detectors: list[tuple[str, re.Pattern[str]]], counters: dict[str, int]
) -> str:
    for stamp, pattern in detectors:

        def _repl(match: re.Match[str], _stamp: str = stamp) -> str:
            counters[_stamp] = counters.get(_stamp, 0) + 1
            return f"[{_stamp}_{counters[_stamp]}]"

        text = pattern.sub(_repl, text)
    return text


def _redact_tokens(text: str, counters: dict[str, int]) -> str:
    def _repl(_match: re.Match[str]) -> str:
        counters[_KEYWORD] = counters.get(_KEYWORD, 0) + 1
        return f"[{_KEYWORD}_{counters[_KEYWORD]}]"

    for pattern in _SECRET_TOKENS:
        text = pattern.sub(_repl, text)
    return text


def _redact_key_value(text: str, counters: dict[str, int]) -> str:
    def _repl(match: re.Match[str]) -> str:
        label = match.group(1)
        counters[_KEYWORD] = counters.get(_KEYWORD, 0) + 1
        return f"{label}[{_KEYWORD}_{counters[_KEYWORD]}]"

    return _KEY_VALUE.sub(_repl, text)


def anonymize(text: str, policy: Policy = DEFAULT_POLICY) -> tuple[str, int]:
    """Redact sensitive substrings from ``text`` and count replacements.

    Returns ``(redacted_text, redactions)``. ``policy`` is one of
    ``secrets``, ``pii`` (default) or ``strict``.
    """
    if policy not in _POLICIES:
        raise ValueError(f"unknown anonymization policy: {policy}")
    counters: dict[str, int] = {}
    result = text
    if policy in ("pii", "strict"):
        result = _redact_patterns(result, _PII_DETECTORS, counters)
    result = _redact_tokens(result, counters)
    result = _redact_key_value(result, counters)
    if policy == "strict":
        result = _redact_patterns(result, [("SECRET", _LONG_DIGITS)], counters)
    total = sum(counters.values())
    return result, total
