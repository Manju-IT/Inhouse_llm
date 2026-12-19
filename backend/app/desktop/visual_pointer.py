"""Windows-only single pointer click. No arbitrary coordinates in tool schemas.

Coordinates come exclusively from a persisted, approved visual proposal and
are checked at the last possible moment. SendInput inserts a single ordered
move/down/up batch; it cannot attest to the receiving application's outcome.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from ._win32 import is_available, get_foreground_window, ensure_dpi_aware
from .errors import DesktopActionError
from .safety import assert_action_live


def _fail(message: str, code: str = "visual_hit_test_failed"):
    raise DesktopActionError(message, code=code)


def absolute_coordinates(x: int, y: int, desktop: tuple[int,int,int,int]):
    """Pixel center to SendInput virtual-screen absolute coordinates."""
    left, top, width, height = desktop
    if width <= 0 or height <= 0 or not (left <= x < left+width and top <= y < top+height):
        _fail("Point is outside the virtual desktop.")
    return ((2*(x-left)+1)*65536//(2*width), (2*(y-top)+1)*65536//(2*height))


def verify_pointer_target(hwnd: int, point: tuple[int,int]):
    if not is_available():
        _fail("Native Windows pointer input is not available.", "visual_pointer_unavailable")
    import win32gui, win32api
    ensure_dpi_aware()
    if get_foreground_window() != hwnd:
        _fail("Approved window is no longer foreground.")
    try:
        hit = win32gui.WindowFromPoint(point)
        # GetAncestor(GA_ROOT) does not follow owner links to other windows.
        # A separate popup is a different target, even if it has the same owner.
        get_ancestor = ctypes.windll.user32.GetAncestor
        get_ancestor.argtypes = [wintypes.HWND, wintypes.UINT]
        get_ancestor.restype = wintypes.HWND
        root = int(get_ancestor(hit, 2) or 0)
        if not hit or root != hwnd or not win32gui.IsWindowEnabled(hit) or not win32gui.IsWindowEnabled(hwnd):
            _fail("Another or disabled window owns the proposed click point.")
        # Avoid dragging, context clicks, Ctrl-clicks, Shift-clicks, etc.
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (1,2,4,5,6,16,17,18,91,92)):
            _fail("Release mouse buttons and modifier keys before approving a visual click.", "visual_input_busy")
    except DesktopActionError:
        raise
    except Exception as exc:
        raise DesktopActionError("Could not verify the window at the click point.", code="visual_hit_test_failed") from exc


def send_single_click(hwnd: int, point: tuple[int,int]):
    verify_pointer_target(hwnd, point)
    import win32api
    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx",wintypes.LONG),("dy",wintypes.LONG),("mouseData",wintypes.DWORD),
                    ("dwFlags",wintypes.DWORD),("time",wintypes.DWORD),("dwExtraInfo",ULONG_PTR)]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("mi",MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type",wintypes.DWORD),("u",INPUT_UNION)]

    def event(x,y,flags):
        return INPUT(type=0,u=INPUT_UNION(mi=MOUSEINPUT(x,y,0,flags,0,0)))

    desktop=tuple(win32api.GetSystemMetrics(i) for i in (76,77,78,79))
    x,y=absolute_coordinates(*point, desktop)
    events=(INPUT*3)(event(x,y,0x8000|0x4000|0x0001),event(0,0,0x0002),event(0,0,0x0004))
    send=ctypes.windll.user32.SendInput
    send.argtypes=[wintypes.UINT,ctypes.POINTER(INPUT),ctypes.c_int]
    send.restype=wintypes.UINT
    verify_pointer_target(hwnd,point)
    assert_action_live()
    try:
        inserted=int(send(3,events,ctypes.sizeof(INPUT)))
    except Exception as exc:
        raise DesktopActionError("Visual input status is unknown. Inspect the target; do not repeat automatically.",code="visual_input_uncertain") from exc
    if inserted != 3:
        # If move/down were queued but up was not, best-effort release to avoid
        # leaving the mouse held. Never attempt another down/click.
        if inserted == 2:
            try:
                release=(INPUT*1)(event(0,0,0x0004))
                send(1,release,ctypes.sizeof(INPUT))
            except Exception:
                pass
        _fail("Windows did not accept the complete input batch. Inspect the target before trying again.", "visual_input_uncertain")
