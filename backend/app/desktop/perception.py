"""Read-only foreground perception pipeline; no visual click authority."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4
from .contracts import WindowInfo
from .errors import DesktopActionError, DesktopProtectedWindowError
from .ocr import OCRResult, OCRService
from .screenshot import ScreenshotService, Bounds


@dataclass(frozen=True)
class VisualObservation:
    snapshot_id: str
    captured_at: str
    width: int
    height: int
    language: str
    result: OCRResult
    region_kind: str = "window"
    occluded_fraction: float = 0.0
    masked_regions: int = 0


class PerceptionService:
    def __init__(self, screenshot: ScreenshotService, ocr: OCRService):
        self.screenshot = screenshot
        self.ocr = ocr

    def availability(self) -> tuple[bool, str | None]:
        ready, reason = self.ocr.availability()
        if not ready:
            return ready, reason
        return self.screenshot.is_available()

    def read(self, window: WindowInfo, max_chars: int, crop: Bounds | None = None) -> VisualObservation:
        if window.is_protected:
            raise DesktopProtectedWindowError()
        ready, reason = self.availability()
        if not ready:
            raise DesktopActionError(reason, code="ocr_unavailable")
        captured = self.screenshot.capture_for_ocr(
            window.handle, expected_pid=window.process_id, expected_title=window.title,
            max_pixels=self.ocr.settings.desktop_ocr_max_pixels, crop=crop,
        )
        if captured.truncated or not captured.bounds or not captured.captured_at:
            raise DesktopActionError("No complete window screenshot was captured.", code="visual_invalid_capture")
        left, top, right, bottom = captured.bounds
        width, height = right-left, bottom-top
        result = self.ocr.recognize(captured.png_bytes, width, height, max_chars, layout="block" if crop else "sparse")
        # If focus/identity/geometry changed during slow OCR, discard result.
        self.screenshot.verify_ocr_capture(window.handle, window.process_id, window.title, captured)
        return VisualObservation(uuid4().hex, captured.captured_at, width, height,
                                 self.ocr.settings.desktop_ocr_language, result, captured.region_kind, captured.occluded_fraction, len(captured.occlusions))
