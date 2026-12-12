"""Session token helpers.

The per-run token is generated once at startup and stored on ``app.state``.
It is echoed by state-changing requests in the ``X-PersonalOS-Token`` header.
Comparison uses :func:`hmac.compare_digest` to avoid timing leaks.
"""

from __future__ import annotations

import hmac
import secrets


def generate_run_token() -> str:
    """Return a fresh 32-byte hex token."""
    return secrets.token_hex(32)


def verify_token(expected: str, provided: str | None) -> bool:
    """Constant-time comparison; returns False if ``provided`` is missing."""
    if not provided:
        return False
    try:
        return hmac.compare_digest(expected, provided)
    except Exception:
        return False