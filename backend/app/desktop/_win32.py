"""Windows native API helpers.

This module is the *only* place in the codebase that imports pywin32
and calls into `ctypes.windll` directly. Every other module accesses
Windows through these wrappers, so an unavailable pywin32 install
degrades the entire desktop subsystem to "unavailable" without
affecting anything else.

Two state-initialization helpers must be called before any win32 API:

- :func:`ensure_dpi_aware` — enables per-monitor DPI awareness. Without
  it, `GetWindowRect` returns scaled coordinates that do not match what
  the user sees, and `pyautogui.click(x, y)` clicks the wrong place.
  Idempotent; must be called once at process startup.
- :func:`co_initialize` — initializes COM on the current thread. pywin32
  and pywinauto both require it. Every worker thread that touches
  Windows APIs must call this and pass the returned token to
  :func:`co_uninitialize` when done. If COM is already initialized on
  the thread (e.g. by a previous call), the function returns a "not
  initialized" token and the caller skips cleanup. This preserves the
  original initializer's responsibility.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import sys


logger = logging.getLogger(__name__)


_IS_WINDOWS = sys.platform == "win32"


if _IS_WINDOWS:  # pragma: no branch
    try:
        import pythoncom  # noqa: F401
        import win32api  # noqa: F401
        import win32con  # noqa: F401
        import win32gui  # noqa: F401
        import win32process  # noqa: F401

        _WIN32_AVAILABLE = True
    except ImportError:  # pragma: no cover - Windows without pywin32
        _WIN32_AVAILABLE = False
else:  # pragma: no cover - non-Windows
    _WIN32_AVAILABLE = False


def is_available() -> bool:
    return _IS_WINDOWS and _WIN32_AVAILABLE


# --- DPI awareness ----------------------------------------------------


_dpi_set = False


def ensure_dpi_aware() -> None:
    """Enable per-monitor DPI awareness. Safe to call multiple times."""
    global _dpi_set
    if _dpi_set or not _IS_WINDOWS:
        return
    _dpi_set = True

    # Per-monitor v2 (Windows 10 1703+).
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass

    # Per-monitor v1 (Windows 8.1+).
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass

    # System DPI (Vista+).
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        logger.info("win32.dpi_awareness_unavailable")


# --- COM lifecycle ----------------------------------------------------


class COMToken:
    """Returned by :func:`co_initialize`. Pass to :func:`co_uninitialize`."""

    __slots__ = ("initialized_here",)

    def __init__(self, initialized_here: bool) -> None:
        self.initialized_here = initialized_here


def co_initialize() -> COMToken:
    """Initialize COM on the current thread.

    Returns a token whose ``initialized_here`` is ``True`` only if this
    call actually initialized COM. If COM was already initialized (by
    a caller up the stack), ``initialized_here`` is ``False`` — the
    caller must not call ``CoUninitialize`` in that case, because doing
    so would tear down COM out from under its original owner.
    """
    if not _IS_WINDOWS:
        return COMToken(False)
    try:
        import pythoncom
    except ImportError:  # pragma: no cover
        return COMToken(False)
    try:
        pythoncom.CoInitialize()
        return COMToken(True)
    except Exception:
        # RPC_E_CHANGED_MODE or already-initialized — either way, do not
        # uninitialize. Mark the token as "we did not initialize", which
        # is conservative and correct.
        return COMToken(False)


def co_uninitialize(token: COMToken) -> None:
    if not token.initialized_here:
        return
    try:
        import pythoncom
        pythoncom.CoUninitialize()
    except Exception:  # pragma: no cover - defensive
        pass


# --- Foreground & window queries -------------------------------------


def get_foreground_window() -> int:
    if not is_available():
        return 0
    try:
        return int(win32gui.GetForegroundWindow() or 0)
    except Exception:  # pragma: no cover - defensive
        return 0


def get_window_title(hwnd: int) -> str:
    if not is_available() or hwnd <= 0:
        return ""
    try:
        return str(win32gui.GetWindowText(hwnd) or "")
    except Exception:
        return ""


def get_window_class(hwnd: int) -> str:
    if not is_available() or hwnd <= 0:
        return ""
    try:
        return str(win32gui.GetClassName(hwnd) or "")
    except Exception:
        return ""


def get_window_pid(hwnd: int) -> int:
    if not is_available() or hwnd <= 0:
        return 0
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid or 0)
    except Exception:
        return 0


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not is_available() or hwnd <= 0:
        return None
    try:
        rect = win32gui.GetWindowRect(hwnd)
        return (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    except Exception:
        return None


def get_extended_frame_bounds(hwnd: int) -> tuple[int, int, int, int] | None:
    """Bounds excluding the invisible resize border, via DWM.

    Falls back to :func:`get_window_rect` if DWM is unavailable.
    """
    if not is_available() or hwnd <= 0:
        return None
    try:
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        rect = ctypes.wintypes.RECT()
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.wintypes.HWND(hwnd),
            ctypes.wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr != 0:
            return get_window_rect(hwnd)
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        return get_window_rect(hwnd)


def is_window(hwnd: int) -> bool:
    if not is_available() or hwnd <= 0:
        return False
    try:
        return bool(win32gui.IsWindow(hwnd))
    except Exception:
        return False


def is_window_visible(hwnd: int) -> bool:
    if not is_available() or hwnd <= 0:
        return False
    try:
        return bool(win32gui.IsWindowVisible(hwnd))
    except Exception:
        return False


def is_window_iconic(hwnd: int) -> bool:
    if not is_available() or hwnd <= 0:
        return False
    try:
        return bool(win32gui.IsIconic(hwnd))
    except Exception:
        return False


def is_window_zoomed(hwnd: int) -> bool:
    if not is_available() or hwnd <= 0:
        return False
    try:
        return bool(win32gui.IsZoomed(hwnd))
    except Exception:
        return False


def is_tool_window(hwnd: int) -> bool:
    """Tool windows are floating palettes — not user-meaningful top-level windows."""
    if not is_available() or hwnd <= 0:
        return False
    try:
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        return bool(ex_style & win32con.WS_EX_TOOLWINDOW)
    except Exception:
        return False


# --- Window state manipulation ---------------------------------------


# Constants from win32con, re-declared here so callers can pass plain ints.
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
SW_HIDE = 0
SW_SHOW = 5


def show_window(hwnd: int, cmd: int) -> bool:
    if not is_available() or hwnd <= 0:
        return False
    try:
        win32gui.ShowWindow(hwnd, cmd)
        return True
    except Exception:
        return False


def set_foreground_window(hwnd: int) -> bool:
    """Request foreground through the normal OS API and verify it.
    
    Do not attach input threads or work around OS foreground restrictions.
    """
    if not is_available() or hwnd <= 0:
        return False
    if get_foreground_window() == hwnd:
        return True
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows may refuse the request; verify actual state regardless.
        pass
    return get_foreground_window() == hwnd


def send_close(hwnd: int) -> bool:
    """Post WM_CLOSE. This is the *polite* close — the app may prompt to save."""
    if not is_available() or hwnd <= 0:
        return False
    try:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return True
    except Exception:
        return False


# --- Enumeration ------------------------------------------------------


def enum_top_level_windows(*, limit: int = 500) -> list[int]:
    """Return up to ``limit`` top-level window handles (unfiltered)."""
    if not is_available():
        return []
    handles: list[int] = []

    def _collect(hwnd: int, _lparam) -> bool:
        handles.append(hwnd)
        return len(handles) < limit

    try:
        win32gui.EnumWindows(_collect, None)
    except Exception:  # pragma: no cover - defensive
        pass
    return handles


# --- Process helpers --------------------------------------------------


def process_name_for_pid(pid: int) -> str | None:
    """Return the process image name (e.g. ``notepad.exe``) or ``None``."""
    if pid <= 0:
        return None
    try:
        import psutil
    except ImportError:
        return None
    try:
        proc = psutil.Process(pid)
        name = proc.name()
        return str(name) if name else None
    except Exception:
        return None

def visible_windows_above(hwnd: int) -> list[tuple[int, tuple[int, int, int, int]]] | None:
    """Return visible, non-minimized top-level windows above hwnd in Z order.

    None means the bounds/Z-order could not be established. DWM cloaked
    windows on another virtual desktop do not cover pixels.
    """
    if not is_available() or not is_window(hwnd):
        return None
    try:
        above = []
        visited = {hwnd}
        current = hwnd
        for _ in range(1000):
            current = int(win32gui.GetWindow(current, win32con.GW_HWNDPREV) or 0)
            if not current:
                return above
            if current in visited:
                return None
            visited.add(current)
            if not is_window_visible(current) or is_window_iconic(current):
                continue
            cloaked = ctypes.wintypes.DWORD()
            try:
                hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    ctypes.wintypes.HWND(current), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                if hr == 0 and cloaked.value:
                    continue
            except (AttributeError, OSError):
                pass
            bounds = get_extended_frame_bounds(current)
            if bounds is None:
                return None
            above.append((current, bounds))
        return None
    except Exception:
        return None
