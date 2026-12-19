"""Window enumeration and state manipulation.

Only *top-level, visible, titled* windows are enumerated. Helper windows
(tool windows, invisible windows without titles) are filtered out —
they are not what a user means by "a window" and they are not safely
automatable without additional context.

Protected windows (UAC, Windows Security, etc.) are *listed* so the UI
can render them with a lock icon, but every state-changing operation
rejects them via :meth:`WindowService._assert_not_protected`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from ..config import Settings
from ..database.enums import DesktopWindowState
from ._win32 import (
    SW_MAXIMIZE,
    SW_MINIMIZE,
    SW_RESTORE,
    ensure_dpi_aware,
    enum_top_level_windows,
    get_extended_frame_bounds,
    get_foreground_window,
    get_window_class,
    get_window_pid,
    get_window_rect,
    get_window_title,
    is_available,
    is_tool_window,
    is_window,
    is_window_iconic,
    is_window_visible,
    is_window_zoomed,
    process_name_for_pid,
    send_close,
    set_foreground_window,
    show_window,
)
from .contracts import WindowInfo
from .safety import assert_action_live
from .errors import (
    DesktopActionError,
    DesktopNotAvailableError,
    DesktopProtectedWindowError,
    DesktopWindowNotFoundError,
)


logger = logging.getLogger(__name__)


class WindowService:
    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings

    # --- Availability -------------------------------------------------

    def is_available(self) -> tuple[bool, str | None]:
        if not is_available():
            return (
                False,
                "pywin32 is not installed or the platform is not Windows.",
            )
        return True, None

    # --- Enumeration -------------------------------------------------

    def list_windows(self) -> list[WindowInfo]:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        ensure_dpi_aware()

        active_handle = get_foreground_window()
        handles = enum_top_level_windows(limit=self.settings.desktop_window_search_max)
        windows: list[WindowInfo] = []
        for hwnd in handles:
            if not is_window(hwnd):
                continue
            if not is_window_visible(hwnd):
                continue
            if is_tool_window(hwnd):
                continue
            title = get_window_title(hwnd)
            if not title:
                continue
            info = self._build_window_info(
                hwnd, title=title, active_handle=active_handle
            )
            if info is not None:
                windows.append(info)
        return windows

    def get_window(self, hwnd: int) -> WindowInfo | None:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        if not is_window(hwnd):
            return None
        title = get_window_title(hwnd)
        if not title:
            return None
        return self._build_window_info(
            hwnd, title=title, active_handle=get_foreground_window()
        )

    def get_active_window(self) -> WindowInfo | None:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        hwnd = get_foreground_window()
        if hwnd <= 0:
            return None
        title = get_window_title(hwnd)
        if not title:
            return None
        return self._build_window_info(hwnd, title=title, active_handle=hwnd)

    # --- State manipulation ------------------------------------------

    def activate(self, hwnd: int, *, expected_pid: int | None = None, expected_title: str | None = None) -> None:
        self._assert_exists(hwnd)
        self._assert_not_protected(hwnd)
        assert_action_live()
        pid = get_window_pid(hwnd)
        title = get_window_title(hwnd)
        if ((expected_pid is not None and pid != expected_pid) or
                (expected_title is not None and title != expected_title)):
            raise DesktopActionError("Window identity changed before activation.", code="focus_target_changed")
        if get_foreground_window() == hwnd:
            return
        if is_window_iconic(hwnd):
            show_window(hwnd, SW_RESTORE)
        import time
        for _ in range(3):
            assert_action_live()
            self._assert_exists(hwnd)
            self._assert_not_protected(hwnd)
            if get_window_pid(hwnd) != pid or get_window_title(hwnd) != title:
                raise DesktopActionError("Window identity changed during activation.", code="focus_target_changed")
            if set_foreground_window(hwnd):
                return
            time.sleep(.15)
            if get_foreground_window() == hwnd:
                return
        if get_foreground_window() != hwnd:
            raise DesktopActionError(
                "Windows refused the foreground request. Use an accessible Invoke/Value action instead, "
                "or activate this window manually if keyboard input is required.",
                code="activate_failed",
            )

    def minimize(self, hwnd: int) -> None:
        self._assert_exists(hwnd)
        self._assert_not_protected(hwnd)
        if not show_window(hwnd, SW_MINIMIZE):
            raise DesktopActionError(
                "Failed to minimize the window.", code="minimize_failed"
            )

    def maximize(self, hwnd: int) -> None:
        self._assert_exists(hwnd)
        self._assert_not_protected(hwnd)
        if not show_window(hwnd, SW_MAXIMIZE):
            raise DesktopActionError(
                "Failed to maximize the window.", code="maximize_failed"
            )

    def restore(self, hwnd: int) -> None:
        self._assert_exists(hwnd)
        self._assert_not_protected(hwnd)
        if not show_window(hwnd, SW_RESTORE):
            raise DesktopActionError(
                "Failed to restore the window.", code="restore_failed"
            )

    def close(self, hwnd: int) -> None:
        self._assert_exists(hwnd)
        self._assert_not_protected(hwnd)
        if not send_close(hwnd):
            raise DesktopActionError(
                "Failed to post a close message.", code="close_failed"
            )

    # --- Bounds ------------------------------------------------------

    def get_bounds(self, hwnd: int) -> tuple[int, int, int, int] | None:
        self._assert_exists(hwnd)
        return get_window_rect(hwnd)

    def get_frame_bounds(self, hwnd: int) -> tuple[int, int, int, int] | None:
        self._assert_exists(hwnd)
        return get_extended_frame_bounds(hwnd)

    # --- Protection --------------------------------------------------

    def is_protected_title(self, title: str) -> bool:
        if not title:
            return False
        lowered = title.lower()
        for pattern in self.settings.desktop_protected_window_titles:
            if pattern.lower() in lowered:
                return True
        return False

    # --- Internals ---------------------------------------------------

    def _assert_exists(self, hwnd: int) -> None:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        if not is_window(hwnd):
            raise DesktopWindowNotFoundError()

    def _assert_not_protected(self, hwnd: int) -> None:
        title = get_window_title(hwnd)
        if self.is_protected_title(title):
            raise DesktopProtectedWindowError(
                f"Window '{title[:80]}' is protected and cannot be automated."
            )

    def _build_window_info(
        self, hwnd: int, *, title: str, active_handle: int
    ) -> WindowInfo | None:
        pid = get_window_pid(hwnd)
        if pid <= 0:
            return None
        state = self._compute_state(hwnd)
        bounds = get_window_rect(hwnd)
        return WindowInfo(
            handle=int(hwnd),
            title=title,
            process_id=pid,
            process_name=process_name_for_pid(pid),
            class_name=get_window_class(hwnd) or None,
            is_active=(int(hwnd) == int(active_handle)),
            is_visible=is_window_visible(hwnd),
            state=state,
            bounds=bounds,
            is_protected=self.is_protected_title(title),
        )

    @staticmethod
    def _compute_state(hwnd: int) -> DesktopWindowState:
        if not is_window_visible(hwnd):
            return DesktopWindowState.HIDDEN
        if is_window_iconic(hwnd):
            return DesktopWindowState.MINIMIZED
        if is_window_zoomed(hwnd):
            return DesktopWindowState.MAXIMIZED
        return DesktopWindowState.NORMAL


__all__ = ["WindowService"]