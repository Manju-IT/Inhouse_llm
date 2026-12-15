"""Exception hierarchy for the desktop subsystem.

Concrete implementations (discovery, windows, UIA, fallback) raise these;
the tool layer maps them to ``ToolPermanentError`` / ``ToolRecoverableError``.
"""

from __future__ import annotations


class DesktopActionError(Exception):
    code = "desktop_action_error"
    default_message = "The desktop action reported an error."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict | None = None,
    ) -> None:
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details = details or {}


class DesktopNotAvailableError(DesktopActionError):
    """Feature flag off, missing packages, or not on Windows."""

    code = "desktop_not_available"
    default_message = (
        "Windows desktop automation is not available. Ensure "
        "PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true and that the optional "
        "desktop dependencies are installed."
    )


class DesktopConfigurationError(DesktopActionError):
    code = "desktop_not_configured"
    default_message = "Windows desktop automation is not configured."


class DesktopStoppedError(DesktopActionError):
    """Emergency stop is active."""

    code = "desktop_stopped"
    default_message = (
        "Desktop actions are temporarily blocked by the emergency stop."
    )


class DesktopProtectedWindowError(DesktopActionError):
    """The target window is on the protected list (UAC, Windows Security, …)."""

    code = "desktop_protected_window"
    default_message = (
        "This window is protected and cannot be automated. Handle it "
        "manually."
    )


class DesktopForegroundError(DesktopActionError):
    """The target window is not the current foreground window."""

    code = "desktop_not_foreground"
    default_message = (
        "The target window is not the current foreground window. Bring "
        "it to the front and retry."
    )


class DesktopWindowNotFoundError(DesktopActionError):
    code = "desktop_window_not_found"
    default_message = "The specified window does not exist."


class DesktopStaleControlError(DesktopActionError):
    """A control was addressed via a stale observation."""

    code = "desktop_stale_control"
    default_message = (
        "The observation is stale. Re-observe the window before acting."
    )