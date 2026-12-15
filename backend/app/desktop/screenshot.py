"""Screenshot capture for the desktop subsystem.

Two modes:

- ``capture_screen`` — the whole primary monitor.
- ``capture_window(hwnd)`` — the window's DWM extended frame bounds.

Uses ``mss`` for pixel capture (fast, no PIL round-trip for the raw
grab) and ``mss.tools.to_png`` for encoding. Bound to
``settings.desktop_screenshot_max_bytes``: if the PNG exceeds the bound,
we reduce JPEG-like quality is not applicable to PNG — instead we return
``truncated=True`` and the caller decides whether to request a smaller
region.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..config import Settings
from ._win32 import (
    ensure_dpi_aware,
    get_extended_frame_bounds,
    is_available,
    is_window,
)
from .errors import (
    DesktopActionError,
    DesktopNotAvailableError,
    DesktopWindowNotFoundError,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapturedImage:
    png_bytes: bytes
    truncated: bool
    source: str  # "screen" or "window"


class ScreenshotService:
    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings

    def is_available(self) -> tuple[bool, str | None]:
        if not is_available():
            return (
                False,
                "pywin32 is not installed or the platform is not Windows.",
            )
        try:
            import mss  # noqa: F401
        except ImportError:
            return False, "mss is not installed."
        return True, None

    # --- Capture -----------------------------------------------------

    def capture_screen(self) -> CapturedImage:
        available, reason = self.is_available()
        if not available:
            raise DesktopNotAvailableError(reason or "Screenshot unavailable.")
        ensure_dpi_aware()
        try:
            import mss
            from mss.tools import to_png
        except ImportError as exc:
            raise DesktopNotAvailableError(
                "mss is not installed."
            ) from exc

        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1]  # primary monitor
                shot = sct.grab(monitor)
                png = to_png(shot.rgb, shot.size)
        except Exception as exc:
            raise DesktopActionError(
                f"Screen capture failed: {type(exc).__name__}",
                code="screen_capture_failed",
            ) from exc

        return self._maybe_truncate(png, source="screen")

    def capture_window(self, hwnd: int) -> CapturedImage:
        available, reason = self.is_available()
        if not available:
            raise DesktopNotAvailableError(reason or "Screenshot unavailable.")
        if not is_window(hwnd):
            raise DesktopWindowNotFoundError()
        ensure_dpi_aware()

        bounds = get_extended_frame_bounds(hwnd)
        if bounds is None or len(bounds) != 4:
            raise DesktopActionError(
                "Could not determine the window bounds.",
                code="bounds_unavailable",
            )
        left, top, right, bottom = bounds
        width = max(1, right - left)
        height = max(1, bottom - top)

        try:
            import mss
            from mss.tools import to_png
        except ImportError as exc:
            raise DesktopNotAvailableError(
                "mss is not installed."
            ) from exc

        try:
            with mss.mss() as sct:
                monitor = {
                    "left": int(left),
                    "top": int(top),
                    "width": int(width),
                    "height": int(height),
                }
                shot = sct.grab(monitor)
                png = to_png(shot.rgb, shot.size)
        except Exception as exc:
            raise DesktopActionError(
                f"Window capture failed: {type(exc).__name__}",
                code="window_capture_failed",
            ) from exc

        return self._maybe_truncate(png, source="window")

    # --- Internals ---------------------------------------------------

    def _maybe_truncate(self, png: bytes, *, source: str) -> CapturedImage:
        max_bytes = self.settings.desktop_screenshot_max_bytes
        if len(png) <= max_bytes:
            return CapturedImage(png_bytes=png, truncated=False, source=source)
        # Do not corrupt the PNG — return the head and flag it. The
        # caller will see a broken image and knows to request a narrower
        # region, or can request a lower-resolution capture (future).
        logger.info(
            "desktop.screenshot.truncated",
            extra={"source": source, "size": len(png), "max": max_bytes},
        )
        return CapturedImage(
            png_bytes=png[:max_bytes], truncated=True, source=source
        )


__all__ = ["CapturedImage", "ScreenshotService"]