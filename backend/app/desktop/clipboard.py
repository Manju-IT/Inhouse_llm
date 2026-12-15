"""Narrow clipboard operations.

``pyperclip`` is used. The clipboard is **never** continuously monitored.
Operations are:

- ``save`` — read the current clipboard text. Returns ``None`` if the
  clipboard contains non-text data (images, files) — we do not attempt
  to preserve binary clipboard content, and we do not return it.
- ``restore`` — write back a previously saved value. If the previous
  value was ``None``, we clear the clipboard.
- ``write`` — write new text, bounded by ``max_chars``.
- ``read`` — read the clipboard as text, bounded by ``max_chars``,
  with a ``truncated`` flag.

The bound is a security feature: the model never gets an unbounded
paste of whatever is on the user's clipboard. Sensitive content (passwords
copied from a password manager) is common on the Windows clipboard, so
the API layer also applies ``redact`` before serializing to the frontend.
"""

from __future__ import annotations

import logging

from ..security.redaction import redact
from .errors import DesktopActionError, DesktopNotAvailableError


logger = logging.getLogger(__name__)


class ClipboardService:
    def __init__(self) -> None:
        try:
            import pyperclip  # noqa: F401
            self._available = True
        except ImportError:
            self._available = False

    def is_available(self) -> tuple[bool, str | None]:
        if not self._available:
            return False, "pyperclip is not installed."
        return True, None

    # --- Save / restore ----------------------------------------------

    def save(self) -> str | None:
        if not self._available:
            return None
        try:
            import pyperclip
            text = pyperclip.paste()
        except Exception as exc:
            logger.info(
                "desktop.clipboard.save_failed", extra={"error": type(exc).__name__}
            )
            return None
        if not isinstance(text, str):
            return None
        return text

    def restore(self, previous: str | None) -> None:
        if not self._available:
            return
        try:
            import pyperclip
            pyperclip.copy(previous or "")
        except Exception as exc:
            logger.info(
                "desktop.clipboard.restore_failed",
                extra={"error": type(exc).__name__},
            )

    # --- Read / write ------------------------------------------------

    def write(self, text: str, *, max_chars: int = 200_000) -> None:
        if not self._available:
            raise DesktopNotAvailableError("pyperclip is not installed.")
        if text is None:
            text = ""
        if len(text) > max_chars:
            text = text[:max_chars]
        try:
            import pyperclip
            pyperclip.copy(text)
        except Exception as exc:
            raise DesktopActionError(
                f"Clipboard write failed: {type(exc).__name__}",
                code="clipboard_write_failed",
            ) from exc

    def read(self, *, max_chars: int = 10_000) -> tuple[str, bool]:
        if not self._available:
            raise DesktopNotAvailableError("pyperclip is not installed.")
        try:
            import pyperclip
            text = pyperclip.paste()
        except Exception as exc:
            raise DesktopActionError(
                f"Clipboard read failed: {type(exc).__name__}",
                code="clipboard_read_failed",
            ) from exc
        if not isinstance(text, str):
            return "", False
        truncated = len(text) > max_chars
        value = text[:max_chars] if truncated else text
        # Redact before returning. Redaction is deterministic and cheap;
        # doing it here ensures the caller (API) cannot accidentally
        # forward unredacted clipboard content.
        redacted = redact(value) or ""
        return redacted, truncated


__all__ = ["ClipboardService"]