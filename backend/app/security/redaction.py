"""Deterministic redaction of likely secrets from arbitrary text and dicts.

Redaction is applied defensively: log records, audit `details`, and API
error `details` pass through :func:`redact`. It does not guess at semantics —
it only replaces well-known token shapes and obvious key names.
"""

from __future__ import annotations

import re
from typing import Any


REDACTED = "***REDACTED***"


_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Bearer tokens in headers or log strings
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-/+=]{8,}"), REDACTED),
    # Basic auth
    (re.compile(r"(?i)basic\s+[A-Za-z0-9+/=]{8,}"), REDACTED),
    # OpenAI-style keys
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), REDACTED),
    # Google OAuth tokens
    (re.compile(r"ya29\.[A-Za-z0-9_\-]{20,}"), REDACTED),
    # JWT
    (re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), REDACTED),
    # Generic "password=..." / "secret=..." (values >= 6 chars)
    (
        re.compile(
            r"(?i)(password|secret|token|api[_-]?key)\s*[=:]\s*[^\s,;\"']{6,}"
        ),
        r"\1=" + REDACTED,
    ),
)


_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "set-cookie",
        "session",
        "session_token",
        "x-personalos-token",
    }
)


def redact(text: str | None) -> str | None:
    """Return ``text`` with known secret shapes replaced."""
    if not text:
        return text
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_dict(data: Any) -> Any:
    """Recursively redact a JSON-like structure.

    Keys whose lower-cased name is in :data:`_SENSITIVE_KEYS` have their values
    replaced entirely. String leaves pass through :func:`redact`.
    """
    if isinstance(data, dict):
        output: dict[Any, Any] = {}
        for key, value in data.items():
            if isinstance(key, str) and key.lower() in _SENSITIVE_KEYS:
                output[key] = REDACTED
            else:
                output[key] = redact_dict(value)
        return output
    if isinstance(data, (list, tuple)):
        return [redact_dict(item) for item in data]
    if isinstance(data, str):
        return redact(data)
    return data