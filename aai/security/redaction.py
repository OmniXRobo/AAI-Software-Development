"""Secret redaction for prompts, tool output, logs and audit records.

Patterns adapted from SkyGuard QA Enterprise ``qa_platform/logging_setup.py`` and extended with
private keys, connection strings and common token formats.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "***REDACTED***"

_SECRET_KEY = re.compile(
    r"(^|[_-])(pat|token|password|passwd|pwd|secret|api[_-]?key|apikey|authorization|credentials?|private[_-]?key)$",
    re.I,
)
_PATTERNS: list[tuple[re.Pattern[str], Any]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), REDACTED),
    (re.compile(r"(?i)(authorization\s*[:=]\s*)(basic|bearer)\s+[A-Za-z0-9+/=._-]+"), lambda m: m.group(1) + REDACTED),
    (re.compile(r"(?i)\b(basic|bearer)\s+[A-Za-z0-9+/=._-]{12,}"), lambda m: m.group(1) + " " + REDACTED),
    # key = "literal" / key: 'literal' / "key": "literal": the quoted value
    (re.compile(r"(?i)((?:pat|token|password|passwd|pwd|secret|api[_-]?key)[\"']?\s*[:=]\s*)([\"'])([^\"'\n]+)\2"),
     lambda m: m.group(1) + m.group(2) + REDACTED + m.group(2)),
    # key=value with no spaces (properties, .env, URLs): the value
    (re.compile(r"(?i)((?:pat|token|password|passwd|pwd|secret|api[_-]?key)=)([^\s\"',;&}]+)"),
     lambda m: m.group(1) + REDACTED),
    # key: value / key = value unquoted (YAML, prose): only a value that looks like a secret, so that code such
    # as "password: str" or "token = header.split()" stays readable. Found in the Bus Trip acceptance test: the
    # agents saw their own login code as ***REDACTED*** and could neither review nor edit it.
    (re.compile(r"(?i)((?:pat|token|password|passwd|pwd|secret|api[_-]?key)\s*[:=]\s*)"
                r"(?=[^\s\"',;}()]*[0-9!@#$%^&*+/])(?![^\s\"',;}()]*[.(])([^\s\"',;}()]{6,})(?=[\s,;}]|$)"),
     lambda m: m.group(1) + REDACTED),
    (re.compile(r"(?i)(\w+://[^:/\s]+:)([^@\s]+)(@)"), lambda m: m.group(1) + REDACTED + m.group(3)),
    (re.compile(r"\b(gh[pousr]|github_pat|glpat|xox[abprs])[_-][A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}|\bAIza[A-Za-z0-9_-]{35}"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),  # a signed web token (JWT)
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REDACTED),
]


def redact_text(text: str) -> str:
    out = text
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return out


def redact(value: Any) -> Any:
    """Recursively redact secrets from dicts, lists and strings."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if isinstance(k, str) and _SECRET_KEY.search(k) and v not in (None, "") else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
