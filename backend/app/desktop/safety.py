"""Protected-window policy and the emergency-stop flag.

The emergency stop is a time-limited, process-wide block. When active,
every *action* (launch, click, type, activate, close, mouse, clipboard
write) is refused before it executes. *Queries* (list windows, observe,
read text, screenshot, clipboard read) remain permitted so the user can
inspect state and the agent can report the situation.

Why time-limited instead of manual-only: an accidental trigger (a stray
``Ctrl+Alt+Del`` interception, a bad actor in a prompt) should not lock
the whole subsystem until restart. Thirty seconds is enough to interrupt
a runaway action sequence; if the user needs more, they can re-trigger.

Why process-wide instead of per-task: pyautogui and pywinauto both use
system-wide input (SendInput / UIA patterns). A stop on task A must also
block task B's input, otherwise the input stream is not actually halted.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from ..config import Settings
from ..database.enums import DesktopWindowState
from ._win32 import get_window_title, is_window
from .contracts import WindowInfo
from .errors import DesktopProtectedWindowError, DesktopStoppedError


logger = logging.getLogger(__name__)


class EmergencyStop:
    """Process-wide, time-limited block on desktop actions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stops_at: datetime | None = None
        self._last_triggered_at: datetime | None = None

    # --- Control ------------------------------------------------------

    def activate(self, duration_seconds: float) -> datetime:
        """Block actions until ``now + duration_seconds``.

        If a stop is already active with a later deadline, we extend to
        the later of the two — never shorten an active stop.
        """
        duration = max(1.0, float(duration_seconds))
        deadline = datetime.now(timezone.utc) + timedelta(seconds=duration)
        with self._lock:
            if self._stops_at is not None and self._stops_at > deadline:
                return self._stops_at
            self._stops_at = deadline
            self._last_triggered_at = datetime.now(timezone.utc)
        logger.warning(
            "desktop.emergency_stop_activated",
            extra={"duration_seconds": duration, "stops_at": deadline.isoformat()},
        )
        return deadline

    def clear(self) -> None:
        """Immediately deactivate the stop (used by tests, not by endpoints)."""
        with self._lock:
            self._stops_at = None

    # --- Query --------------------------------------------------------

    def is_active(self) -> bool:
        with self._lock:
            if self._stops_at is None:
                return False
            if datetime.now(timezone.utc) >= self._stops_at:
                self._stops_at = None
                return False
            return True

    def status(self) -> tuple[bool, float, datetime | None]:
        with self._lock:
            if self._stops_at is None:
                return False, 0.0, None
            now = datetime.now(timezone.utc)
            if now >= self._stops_at:
                self._stops_at = None
                return False, 0.0, None
            remaining = max(0.0, (self._stops_at - now).total_seconds())
            return True, remaining, self._stops_at

    def assert_not_stopped(self) -> None:
        if self.is_active():
            _, remaining, _ = self.status()
            raise DesktopStoppedError(
                f"Desktop actions are blocked by the emergency stop "
                f"({remaining:.0f}s remaining)."
            )


# --- Protected windows -----------------------------------------------


def is_protected_title(settings: Settings, title: str) -> bool:
    """Return ``True`` if ``title`` matches any protected pattern.

    Substring matching is used because Windows titles are versioned and
    localized ("User Account Control - Windows Security" vs. "User
    Account Control"). Matching a mandatory pattern is sufficient to
    reject the window — we do not need to match the exact phrasing.
    """
    if not title:
        return False
    lowered = title.lower()
    for pattern in settings.desktop_protected_window_titles:
        if pattern.lower() in lowered:
            return True
    return False


def assert_not_protected(settings: Settings, hwnd: int) -> None:
    """Raise :class:`DesktopProtectedWindowError` if ``hwnd`` is protected."""
    if not is_window(hwnd):
        return  # Not found handled by caller; do not claim protection
    title = get_window_title(hwnd)
    if is_protected_title(settings, title):
        raise DesktopProtectedWindowError(
            f"Window '{title[:80]}' is protected and cannot be automated."
        )


def filter_protected_windows(
    settings: Settings, windows: list[WindowInfo]
) -> list[WindowInfo]:
    """Return a copy of ``windows`` with ``is_protected`` computed.

    The caller (``WindowService.list_windows``) already sets
    ``is_protected`` on each ``WindowInfo``. This function exists so
    that a future refactor cannot accidentally drop the flag: it is the
    canonical way to enrich a window list before returning it.
    """
    return [
        WindowInfo(
            handle=w.handle,
            title=w.title,
            process_id=w.process_id,
            process_name=w.process_name,
            class_name=w.class_name,
            is_active=w.is_active,
            is_visible=w.is_visible,
            state=w.state,
            bounds=w.bounds,
            is_protected=w.is_protected or is_protected_title(settings, w.title),
        )
        for w in windows
    ]


__all__ = [
    "EmergencyStop",
    "assert_not_protected",
    "filter_protected_windows",
    "is_protected_title",
]

# In a worker, a cancelled waiter cannot interrupt Windows/COM. Check the
# cancellation flag and emergency stop immediately before specialized writes.
from contextvars import ContextVar
_action_guard: ContextVar = ContextVar("desktop_action_guard", default=None)

def assert_action_live() -> None:
    guard = _action_guard.get()
    if guard is not None:
        guard()
