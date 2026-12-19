"""Bounded pixel capture. Window capture is foreground-only and fail-closed.

MSS captures the visible desktop pixels, not an off-screen window surface.
We therefore verify window identity, geometry and overlapping windows before
and after capture. OCR never captures the full monitor or persists PNGs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from ._win32 import (
    ensure_dpi_aware, get_extended_frame_bounds, is_available, is_window,
    get_foreground_window, get_window_pid, get_window_title,
    is_window_visible, is_window_iconic, visible_windows_above,
)
from .errors import (
    DesktopActionError, DesktopNotAvailableError, DesktopWindowNotFoundError,
    DesktopForegroundError,
)
from .safety import assert_not_protected
from ..config import Settings

Bounds = tuple[int, int, int, int]


@dataclass(frozen=True)
class CapturedImage:
    png_bytes: bytes
    truncated: bool
    source: str
    bounds: Bounds | None = None
    captured_at: str | None = None
    window_bounds: Bounds | None = None
    occlusions: tuple[Bounds, ...] = ()
    occluded_fraction: float = 0.0
    region_kind: str = "window"


def intersects(a: Bounds, b: Bounds) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def contains(outer: Bounds, inner: Bounds) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def intersection(a: Bounds, b: Bounds) -> Bounds | None:
    value = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return value if value[0] < value[2] and value[1] < value[3] else None


def covered_area(rects: tuple[Bounds, ...]) -> int:
    """Union area, without counting overlapping overlays twice."""
    xs = sorted({x for r in rects for x in (r[0], r[2])})
    total = 0
    for left, right in zip(xs, xs[1:]):
        ys = sorted((r[1], r[3]) for r in rects if r[0] < right and r[2] > left)
        if not ys:
            continue
        start, end = ys[0]
        length = 0
        for top, bottom in ys[1:]:
            if top > end:
                length += end-start
                start, end = top, bottom
            else:
                end = max(end, bottom)
        total += (right-left)*(length+end-start)
    return total


def redact_overlays(rgb: bytes, bounds: Bounds, occlusions: tuple[Bounds, ...]) -> bytes:
    """Replace covered pixels before PNG encoding; do not send overlay text to OCR."""
    if not occlusions:
        return rgb
    width, height = bounds[2]-bounds[0], bounds[3]-bounds[1]
    if len(rgb) != width*height*3:
        raise DesktopActionError("Screen buffer size did not match capture geometry.", code="visual_invalid_capture")
    data = bytearray(rgb)
    for overlay in occlusions:
        clipped = intersection(bounds, overlay)
        if clipped is None:
            continue
        x1, y1, x2, y2 = clipped
        row = b"\xff" * ((x2-x1)*3)
        for y in range(y1-bounds[1], y2-bounds[1]):
            start = (y*width+x1-bounds[0])*3
            data[start:start+len(row)] = row
    return bytes(data)


class ScreenshotService:
    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings

    def is_available(self) -> tuple[bool, str | None]:
        if not is_available():
            return False, "pywin32 is not installed or the platform is not Windows."
        try:
            import mss
        except ImportError:
            return False, "mss is not installed."
        return True, None

    def _require_available(self):
        available, reason = self.is_available()
        if not available:
            raise DesktopNotAvailableError(reason or "Screenshot unavailable.")
        ensure_dpi_aware()

    def _identity_bounds(self, hwnd: int, pid: int, title: str) -> Bounds:
        if not is_window(hwnd):
            raise DesktopWindowNotFoundError()
        assert_not_protected(self.settings, hwnd)
        if (get_foreground_window() != hwnd or not is_window_visible(hwnd) or is_window_iconic(hwnd)):
            raise DesktopForegroundError("The requested window must be visible and foreground for pixel capture.")
        if pid <= 0 or not title or get_window_pid(hwnd) != pid or get_window_title(hwnd) != title:
            raise DesktopActionError("Window identity changed; no visual result returned.", code="visual_target_changed")
        bounds = get_extended_frame_bounds(hwnd)
        if not bounds or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
            raise DesktopActionError("Could not determine the visible window bounds.", code="bounds_unavailable")
        return bounds

    def verify_target(self, hwnd: int, pid: int, title: str) -> Bounds:
        bounds = self._identity_bounds(hwnd, pid, title)
        above = visible_windows_above(hwnd)
        if above is None:
            raise DesktopActionError("Could not verify that the window is unobscured.", code="visual_visibility_unknown")
        if any(intersects(bounds, other) for _, other in above):
            raise DesktopActionError("Another window or overlay covers the requested window. Dismiss it and retry.", code="visual_window_occluded")
        return bounds

    def _capture(self, sct, bounds: Bounds, source: str, *, max_pixels: int,
                 occlusions: tuple[Bounds, ...] = ()) -> CapturedImage:
        from mss.tools import to_png
        left, top, right, bottom = bounds
        width, height = right-left, bottom-top
        if width <= 0 or height <= 0 or width*height > max_pixels:
            raise DesktopActionError("Capture exceeds the pixel limit. Resize the target window and retry.", code="capture_pixel_limit")
        try:
            shot = sct.grab(dict(left=left, top=top, width=width, height=height))
            png = to_png(redact_overlays(shot.rgb, bounds, occlusions), shot.size)
        except Exception as exc:
            raise DesktopActionError(f"Screen capture failed: {type(exc).__name__}", code="screen_capture_failed") from exc
        if len(png) > self.settings.desktop_screenshot_max_bytes:
            # Never emit the first bytes of a PNG (invalid image).
            raise DesktopActionError("Screenshot exceeds the byte limit. Resize the window and retry.", code="capture_byte_limit")
        return CapturedImage(png, False, source, bounds, datetime.now(timezone.utc).isoformat())

    def capture_screen(self) -> CapturedImage:
        """Legacy explicit primary-monitor capture. Not used by OCR."""
        self._require_available()
        active = get_foreground_window()
        if active:
            assert_not_protected(self.settings, active)
        import mss
        with mss.mss() as sct:
            mon = sct.monitors[1]
            bounds = (mon["left"], mon["top"], mon["left"]+mon["width"], mon["top"]+mon["height"])
            return self._capture(sct, bounds, "screen", max_pixels=16_000_000)

    def capture_window(self, hwnd: int, *, expected_pid: int | None = None,
                       expected_title: str | None = None, max_pixels: int = 16_000_000) -> CapturedImage:
        self._require_available()
        pid = expected_pid if expected_pid is not None else get_window_pid(hwnd)
        title = expected_title if expected_title is not None else get_window_title(hwnd)
        bounds = self.verify_target(hwnd, pid, title)
        import mss
        with mss.mss() as sct:
            # Require one monitor: no off-screen pixels or monitor gaps.
            monitors = [(m["left"], m["top"], m["left"]+m["width"], m["top"]+m["height"])
                        for m in sct.monitors[1:]]
            if not any(contains(m, bounds) for m in monitors):
                raise DesktopActionError("Move the whole target window onto one monitor before visual capture.", code="visual_offscreen")
            captured = self._capture(sct, bounds, "window", max_pixels=max_pixels)
        if self.verify_target(hwnd, pid, title) != bounds:
            raise DesktopActionError("Window moved during capture; no visual result returned.", code="visual_target_changed")
        return captured


    def _ocr_geometry(self, hwnd: int, pid: int, title: str, crop: Bounds | None):
        whole = self._identity_bounds(hwnd, pid, title)
        region = crop or whole
        if not contains(whole, region) or region[0] >= region[2] or region[1] >= region[3]:
            raise DesktopActionError("Content region changed or is outside the target window.", code="visual_target_changed")
        above = visible_windows_above(hwnd)
        if above is None:
            raise DesktopActionError("Could not verify the window's visible regions.", code="visual_visibility_unknown")
        # Conservative: mask every intersection (even transparent overlays);
        # add a tiny margin around each reported rectangle for borders/shadows.
        masked = []
        for _, rect in above:
            expanded = (rect[0]-8, rect[1]-8, rect[2]+8, rect[3]+8)
            hit = intersection(region, expanded)
            if hit:
                masked.append(hit)
        occlusions = tuple(sorted(set(masked)))
        ratio = covered_area(occlusions) / ((region[2]-region[0])*(region[3]-region[1]))
        # A substantially hidden window is not a useful OCR target.
        if ratio > 0.35:
            raise DesktopActionError("More than 35% of the requested region is covered. Bring the target fully into view.", code="visual_window_occluded")
        return whole, region, occlusions, ratio

    def capture_for_ocr(self, hwnd: int, *, expected_pid: int, expected_title: str,
                        max_pixels: int, crop: Bounds | None = None) -> CapturedImage:
        self._require_available()
        geometry = self._ocr_geometry(hwnd, expected_pid, expected_title, crop)
        whole, bounds, occlusions, ratio = geometry
        import mss
        with mss.mss() as sct:
            monitors = [(m["left"], m["top"], m["left"]+m["width"], m["top"]+m["height"])
                        for m in sct.monitors[1:]]
            if not any(contains(m, bounds) for m in monitors):
                raise DesktopActionError("Move the requested region onto one monitor before visual capture.", code="visual_offscreen")
            raw = self._capture(sct, bounds, "window", max_pixels=max_pixels, occlusions=occlusions)
        if self._ocr_geometry(hwnd, expected_pid, expected_title, crop) != geometry:
            raise DesktopActionError("Window or overlay moved during capture; retry after it settles.", code="visual_target_changed")
        return CapturedImage(raw.png_bytes, False, "window", bounds, raw.captured_at,
                             whole, occlusions, ratio, "content" if crop else "window")

    def verify_ocr_capture(self, hwnd: int, pid: int, title: str, captured: CapturedImage) -> None:
        crop = captured.bounds if captured.region_kind == "content" else None
        whole, region, masks, fraction = self._ocr_geometry(hwnd, pid, title, crop)
        if (whole, region, masks, fraction) != (captured.window_bounds, captured.bounds,
                                                    captured.occlusions, captured.occluded_fraction):
            raise DesktopActionError("Window or overlay moved during recognition; no visual result returned.", code="visual_target_changed")
