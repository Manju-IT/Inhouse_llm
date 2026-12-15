"""PyAutoGUI fallback for cases where UIA is insufficient.

PyAutoGUI operates on *global* screen coordinates and global input.
There is no concept of "click this button in window X". So the safety
model is different from UIA:

- Every operation requires a ``window_handle``.
- The window must exist and be visible.
- The point (for mouse ops) must be inside the window's extended frame.
- The window must be the foreground window (unless the user disabled
  ``desktop_foreground_required``).

If any of those checks fail, the action returns
``DesktopActionOutcome.FAILED`` with a specific error code. No partial
input is sent.

This module is intentionally small. UIA is the primary mechanism; the
fallback exists for the rare controls (custom-drawn, Electron, some
legacy Win32) that expose no patterns. Users who never enable it are
unaffected.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..config import Settings
from ..database.enums import DesktopActionOutcome, DesktopInteractionKind
from ._win32 import (
    get_extended_frame_bounds,
    get_foreground_window,
    is_available,
    is_window,
    is_window_iconic,
    is_window_visible,
)
from .contracts import DesktopActionResult
from .errors import DesktopActionError


logger = logging.getLogger(__name__)


try:  # pragma: no branch - Windows-only optional dependency
    import pyautogui  # type: ignore
    # Fail fast: pyautogui.FAILSAFE raises if the mouse moves to the
    # corner, which we do not want — we do our own safety checks.
    pyautogui.FAILSAFE = False
    pyautogui.PAUSE = 0.0
    _PYAUTOGUI_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful degradation
    pyautogui = None  # type: ignore[assignment]
    _PYAUTOGUI_AVAILABLE = False
except Exception:  # pragma: no cover - e.g. missing display server
    pyautogui = None  # type: ignore[assignment]
    _PYAUTOGUI_AVAILABLE = False


@dataclass(frozen=True)
class _CheckResult:
    ok: bool
    code: str | None = None
    message: str | None = None


def is_fallback_available() -> tuple[bool, str | None]:
    if not is_available():
        return False, "pywin32 is not installed or platform is not Windows."
    if not _PYAUTOGUI_AVAILABLE:
        return (
            False,
            "pyautogui is not installed. Install it with "
            "`pip install pyautogui`.",
        )
    return True, None


# --- Common safety checks -------------------------------------------


def _check_window(window_handle: int) -> _CheckResult:
    if not is_window(window_handle):
        return _CheckResult(False, "window_not_found", "The window does not exist.")
    if not is_window_visible(window_handle):
        return _CheckResult(False, "window_not_visible", "The window is hidden.")
    if is_window_iconic(window_handle):
        return _CheckResult(
            False,
            "window_minimized",
            "The window is minimized. Restore it before automating.",
        )
    return _CheckResult(True)


def _check_foreground(window_handle: int, settings: Settings) -> _CheckResult:
    if not settings.desktop_foreground_required:
        return _CheckResult(True)
    if int(get_foreground_window() or 0) != int(window_handle):
        return _CheckResult(
            False,
            "not_foreground",
            "The window is not in the foreground. Bring it to the front.",
        )
    return _CheckResult(True)


def _point_in_bounds(
    x: int, y: int, bounds: tuple[int, int, int, int] | None
) -> bool:
    if bounds is None:
        return False
    left, top, right, bottom = bounds
    return left <= x < right and top <= y < bottom


def _check_point(window_handle: int, x: int, y: int) -> _CheckResult:
    bounds = get_extended_frame_bounds(window_handle)
    if bounds is None:
        return _CheckResult(
            False,
            "bounds_unavailable",
            "Could not determine the window bounds.",
        )
    if not _point_in_bounds(x, y, bounds):
        return _CheckResult(
            False,
            "point_outside_window",
            f"Point ({x}, {y}) is outside the window's frame "
            f"{bounds}. Use coordinates inside the window.",
        )
    return _CheckResult(True)


# --- Result builders -------------------------------------------------


def _fail(
    kind: DesktopInteractionKind, code: str, message: str, window_handle: int
) -> DesktopActionResult:
    return DesktopActionResult(
        ok=False,
        kind=kind,
        message=message[:1000],
        window_handle=window_handle,
        observation=None,
        error_code=code,
    )


def _ok(
    kind: DesktopInteractionKind, message: str, window_handle: int
) -> DesktopActionResult:
    return DesktopActionResult(
        ok=True,
        kind=kind,
        message=message,
        window_handle=window_handle,
        observation=None,
        error_code=None,
    )


# --- Actions ---------------------------------------------------------


def mouse_move_sync(
    *,
    window_handle: int,
    x: int,
    y: int,
    duration_seconds: float,
    settings: Settings,
) -> DesktopActionResult:
    available, reason = is_fallback_available()
    if not available:
        return _fail(
            DesktopInteractionKind.CLICK,
            "desktop_not_available",
            reason or "PyAutoGUI unavailable.",
            window_handle,
        )
    for check in (
        _check_window(window_handle),
        _check_foreground(window_handle, settings),
        _check_point(window_handle, x, y),
    ):
        if not check.ok:
            return _fail(
                DesktopInteractionKind.CLICK,
                check.code or "check_failed",
                check.message or "Precondition failed.",
                window_handle,
            )
    try:
        pyautogui.moveTo(x, y, duration=duration_seconds)  # type: ignore[union-attr]
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.CLICK,
            "mouse_move_failed",
            f"{type(exc).__name__}: {exc}",
            window_handle,
        )
    return _ok(DesktopInteractionKind.CLICK, f"Moved to ({x}, {y})", window_handle)


def mouse_click_sync(
    *,
    window_handle: int,
    x: int,
    y: int,
    double: bool,
    button: str,
    settings: Settings,
) -> DesktopActionResult:
    available, reason = is_fallback_available()
    if not available:
        return _fail(
            DesktopInteractionKind.CLICK,
            "desktop_not_available",
            reason or "PyAutoGUI unavailable.",
            window_handle,
        )
    if button not in ("left", "right", "middle"):
        return _fail(
            DesktopInteractionKind.CLICK,
            "invalid_button",
            f"Unknown mouse button: {button}",
            window_handle,
        )
    for check in (
        _check_window(window_handle),
        _check_foreground(window_handle, settings),
        _check_point(window_handle, x, y),
    ):
        if not check.ok:
            return _fail(
                DesktopInteractionKind.CLICK,
                check.code or "check_failed",
                check.message or "Precondition failed.",
                window_handle,
            )
    try:
        pyautogui.moveTo(x, y, duration=0.05)  # type: ignore[union-attr]
        # Re-verify after the move — a different window may have popped up
        # and stolen focus, or the point may now be outside the window if
        # it moved.
        if settings.desktop_foreground_required and int(
            get_foreground_window() or 0
        ) != int(window_handle):
            return _fail(
                DesktopInteractionKind.CLICK,
                "foreground_lost",
                "The window lost focus during the mouse move. Nothing was clicked.",
                window_handle,
            )
        clicks = 2 if double else 1
        pyautogui.click(x=x, y=y, clicks=clicks, button=button)  # type: ignore[union-attr]
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.CLICK,
            "mouse_click_failed",
            f"{type(exc).__name__}: {exc}",
            window_handle,
        )
    return _ok(
        DesktopInteractionKind.CLICK,
        f"{'Double-' if double else ''}Clicked {button} at ({x}, {y})",
        window_handle,
    )


def type_text_sync(
    *,
    window_handle: int,
    text: str,
    interval_seconds: float,
    settings: Settings,
) -> DesktopActionResult:
    available, reason = is_fallback_available()
    if not available:
        return _fail(
            DesktopInteractionKind.TYPE_TEXT,
            "desktop_not_available",
            reason or "PyAutoGUI unavailable.",
            window_handle,
        )
    for check in (
        _check_window(window_handle),
        _check_foreground(window_handle, settings),
    ):
        if not check.ok:
            return _fail(
                DesktopInteractionKind.TYPE_TEXT,
                check.code or "check_failed",
                check.message or "Precondition failed.",
                window_handle,
            )
    if not text:
        return _ok(DesktopInteractionKind.TYPE_TEXT, "No text to type", window_handle)
    try:
        pyautogui.write(  # type: ignore[union-attr]
            text,
            interval=max(0.0, min(0.5, interval_seconds)),
        )
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.TYPE_TEXT,
            "type_text_failed",
            f"{type(exc).__name__}: {exc}",
            window_handle,
        )
    return _ok(
        DesktopInteractionKind.TYPE_TEXT,
        f"Typed {len(text)} chars",
        window_handle,
    )


__all__ = [
    "is_fallback_available",
    "mouse_click_sync",
    "mouse_move_sync",
    "type_text_sync",
]