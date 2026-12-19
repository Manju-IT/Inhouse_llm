"""Verified OCR-label pointer targeting and post-action visual observation.

A visible text label is NOT a proven actionable control. The only mutation is
one approved left click. No images are stored in the proposal or task history.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from time import sleep
import re
from .local_helpers import PROBE_TITLE, _module_process
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from ..config import Settings
from ._win32 import is_available
from .action_selection import ActionRequest
from .contracts import WindowInfo
from .errors import DesktopActionError, DesktopProtectedWindowError
from .ocr import OCRService, OCRResult, TextRegion
from .safety import assert_action_live
from .screenshot import Bounds, CapturedImage, ScreenshotService, contains, intersects
from .visual_pointer import verify_pointer_target, send_single_click

MIN_WORD_CONFIDENCE=85.0
PREVIEW_TTL_SECONDS=300


class VisualClickProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    proposal_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    created_at: datetime
    request: ActionRequest
    window_handle: int = Field(gt=0)
    process_id: int = Field(gt=0)
    window_title: str
    control_name: str
    method: Literal["visual_click"] = "visual_click"
    window_bounds: Bounds
    label_bounds: Bounds  # local to window capture
    point: tuple[int,int]  # screen pixels (computed by native runtime)
    patch_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    confidence: float = Field(ge=0,le=100)
    masked_fraction: float = Field(ge=0,le=0.35)
    occlusions: tuple[Bounds,...] = ()


class VisualClickResult(BaseModel):
    screen_change: Literal["changed","unchanged","unavailable"]
    change_fraction: float | None = Field(default=None,ge=0,le=1)
    message: str
    verified: bool = False
    verification_method: str | None = None
    before_value: int | None = None
    after_value: int | None = None


def read_counter(result: OCRResult) -> int | None:
    """Accept one complete, high-confidence counter observation only."""
    if result.truncated:
        return None
    matches = [(r, re.fullmatch(r"Click count:\s*([0-9]{1,9})", r.text.strip(), re.I)) for r in result.regions]
    matches = [(r, m) for r, m in matches if m]
    if len(matches) != 1:
        return None
    r, m = matches[0]
    if r.minimum_confidence is None or min(r.confidence, r.minimum_confidence) < MIN_WORD_CONFIDENCE:
        return None
    return int(m.group(1))


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def select_label(request: str, result: OCRResult) -> TextRegion:
    """Require a unique complete label, not a substring or a fuzzy match."""
    if sum(c.isalnum() for c in request) < 2:
        raise DesktopActionError("Visual actions require a text label with at least two letters or digits. Use UI Automation for icons or single symbols.",code="visual_label_unsupported")
    if result.truncated:
        raise DesktopActionError("OCR inventory was incomplete. Narrow the view before preparing a visual action.",code="visual_inventory_incomplete")
    choices=[r for r in result.regions if _normalize(r.text)==_normalize(request)]
    if not choices:
        raise DesktopActionError("No exact visible OCR label matched the request. Scan the window and use an exact complete label.",code="visual_label_not_found")
    if len(choices)!=1:
        raise DesktopActionError("Multiple visible OCR labels match. No input sent; narrow the view or use a unique accessible control.",code="visual_label_ambiguous")
    chosen=choices[0]
    if chosen.minimum_confidence is None or min(chosen.confidence,chosen.minimum_confidence)<MIN_WORD_CONFIDENCE:
        raise DesktopActionError("The exact label was recognized with insufficient word confidence. Enlarge the text or use a semantic control.",code="visual_label_low_confidence")
    return chosen


def _image(capture: CapturedImage):
    from PIL import Image
    if not capture.bounds or capture.truncated:
        raise DesktopActionError("No complete visual capture.",code="visual_invalid_capture")
    l,t,r,b=capture.bounds
    try:
        with Image.open(BytesIO(capture.png_bytes)) as source:
            if source.format!="PNG" or source.size!=(r-l,b-t):
                raise ValueError("capture size mismatch")
            return source.convert("RGB")
    except Exception as exc:
        raise DesktopActionError("Could not decode the bounded visual capture.",code="visual_invalid_capture") from exc


def _geometry(capture: CapturedImage, box: Bounds):
    if not capture.bounds or capture.bounds!=capture.window_bounds or capture.region_kind!="window":
        raise DesktopActionError("Visual click requires a complete-window coordinate reference.",code="visual_invalid_capture")
    l,t,r,b=capture.bounds
    w,h=r-l,b-t
    x1,y1,x2,y2=box
    if not contains((0,0,w,h),box) or x2-x1<6 or y2-y1<6:
        raise DesktopActionError("OCR label box is outside the window or too small.",code="visual_invalid_target")
    point=((x1+x2)//2+l,(y1+y2)//2+t)
    # Stay clear of the window frame and include nearby pixels in the hash.
    if not (l+6<=point[0]<r-6 and t+6<=point[1]<b-6):
        raise DesktopActionError("The label is too close to the window edge.",code="visual_invalid_target")
    patch=(max(0,x1-8),max(0,y1-8),min(w,x2+8),min(h,y2+8))
    global_patch=(patch[0]+l,patch[1]+t,patch[2]+l,patch[3]+t)
    if any(intersects(global_patch,mask) for mask in capture.occlusions):
        raise DesktopActionError("The target label or its margin overlaps another window.",code="visual_target_occluded")
    return point,patch


def fingerprint(capture: CapturedImage, box: Bounds) -> tuple[tuple[int,int],str]:
    point,patch=_geometry(capture,box)
    image=_image(capture)
    try:
        crop=image.crop(patch)
        try:
            digest=sha256(str(crop.size).encode()+b":" +crop.tobytes()).hexdigest()
        finally:
            crop.close()
    finally:
        image.close()
    return point,digest


def change_fraction(before: CapturedImage, after: CapturedImage) -> float:
    """Fraction of pixels with any RGB channel differing by at least 20/255."""
    from PIL import ImageChops
    if (before.bounds!=after.bounds or before.occlusions!=after.occlusions
            or before.window_bounds!=after.window_bounds):
        raise DesktopActionError("Window geometry or overlays changed.",code="visual_target_changed")
    a,b=_image(before),_image(after)
    try:
        diff=ImageChops.difference(a,b)
        red,green,blue=diff.split()
        maximum=ImageChops.lighter(ImageChops.lighter(red,green),blue)
        return round(sum(maximum.histogram()[20:])/(a.width*a.height),6)
    finally:
        a.close();b.close()


class VisualActionService:
    def __init__(self, settings: Settings, screenshot: ScreenshotService, ocr: OCRService):
        self.settings=settings
        self.screenshot=screenshot
        self.ocr=ocr

    def availability(self):
        if not self.settings.desktop_visual_actions_enabled:
            return False,"Visual actions are disabled in backend/.env."
        if not is_available():
            return False,"Native Windows pointer input is unavailable."
        try:
            import PIL
        except ImportError:
            return False,"Pillow is missing. Install backend requirements with python -m pip install -r requirements.txt from the backend directory."
        ready,reason=self.ocr.availability()
        return self.screenshot.is_available() if ready else (ready,reason)

    def _require_available(self):
        ok,reason=self.availability()
        if not ok:
            raise DesktopActionError(reason,code="visual_action_unavailable")

    def _capture(self, hwnd, pid, title):
        return self.screenshot.capture_for_ocr(hwnd,expected_pid=pid,expected_title=title,
            max_pixels=self.settings.desktop_ocr_max_pixels,crop=None)

    def _recognize(self, capture: CapturedImage):
        if not capture.bounds:
            raise DesktopActionError("No capture bounds.",code="visual_invalid_capture")
        x1,y1,x2,y2=capture.bounds
        return self.ocr.recognize(capture.png_bytes,x2-x1,y2-y1,16000,layout="sparse")

    def _find(self, capture: CapturedImage, label: str):
        return select_label(label,self._recognize(capture))

    @staticmethod
    def _check_request(request: ActionRequest):
        if request.action!="click" or request.strategy=="semantic" or request.role is not None or request.automation_id is not None:
            raise DesktopActionError("Visual fallback supports only an exact text-labeled click without semantic filters.",code="visual_label_unsupported")

    def prepare(self, window: WindowInfo, request: ActionRequest) -> VisualClickProposal:
        self._require_available()
        self._check_request(request)
        if window.is_protected:
            raise DesktopProtectedWindowError()
        if request.expected_handle is not None and (request.expected_handle,request.expected_process_id)!=(window.handle,window.process_id):
            raise DesktopActionError("Intended window changed.",code="visual_target_changed")
        initial=self._capture(window.handle,window.process_id,window.title)
        label=self._find(initial,request.label)
        point,digest=fingerprint(initial,label.bounds)
        current=self._capture(window.handle,window.process_id,window.title)
        if (current.bounds,current.occlusions)!=(initial.bounds,initial.occlusions) or fingerprint(current,label.bounds)!=(point,digest):
            raise DesktopActionError("Target label changed during recognition. Prepare again.",code="visual_target_changed")
        verify_pointer_target(window.handle,point)
        return VisualClickProposal(proposal_id=uuid4().hex,created_at=datetime.now(timezone.utc),
            request=request,window_handle=window.handle,process_id=window.process_id,window_title=window.title,
            control_name=label.text,window_bounds=initial.bounds,label_bounds=label.bounds,
            point=point,patch_sha256=digest,confidence=min(label.confidence,label.minimum_confidence),
            masked_fraction=initial.occluded_fraction,occlusions=initial.occlusions)

    @staticmethod
    def check_expiry(proposal):
        now=datetime.now(timezone.utc)
        if proposal.created_at.tzinfo is None or not 0<=(now-proposal.created_at).total_seconds()<=PREVIEW_TTL_SECONDS:
            raise DesktopActionError("Visual click preview expired. Prepare a fresh action.",code="action_preview_expired")

    def _verify_capture(self, capture: CapturedImage, proposal: VisualClickProposal):
        if (capture.bounds,capture.occlusions,capture.occluded_fraction)!=(proposal.window_bounds,proposal.occlusions,proposal.masked_fraction):
            raise DesktopActionError("Window geometry or covering regions changed since approval. Prepare again.",code="visual_target_changed")
        if fingerprint(capture,proposal.label_bounds)!=(proposal.point,proposal.patch_sha256):
            raise DesktopActionError("Approved label pixels or position changed. No click sent.",code="visual_target_changed")

    def execute(self, proposal: VisualClickProposal) -> VisualClickResult:
        self._require_available()
        self._check_request(proposal.request)
        self.check_expiry(proposal)
        hwnd,pid,title=proposal.window_handle,proposal.process_id,proposal.window_title
        image=self._capture(hwnd,pid,title)
        self._verify_capture(image,proposal)
        label=self._find(image,proposal.request.label)
        if label.text!=proposal.control_name or label.bounds!=proposal.label_bounds:
            raise DesktopActionError("OCR label or location changed since approval. No click sent.",code="visual_target_changed")
        # Only the known diagnostic has a mechanically defined counter contract.
        baseline = None
        if title == PROBE_TITLE and _normalize(proposal.control_name) == "run probe" and _module_process(pid, "app.desktop.visual_fixture", ()):
            try:
                if not image.occlusions:
                    baseline = read_counter(self._recognize(image))
            except Exception:
                pass
        # A slow OCR call is not a fresh pixel observation. Re-capture just
        # before the native hit test and single ordered input batch.
        before=self._capture(hwnd,pid,title)
        self._verify_capture(before,proposal)
        if baseline is not None and change_fraction(image,before) != 0:
            baseline = None  # stale baseline; do not infer a transition
        self.screenshot.verify_ocr_capture(hwnd,pid,title,before)
        self.check_expiry(proposal)
        verify_pointer_target(hwnd,proposal.point)
        assert_action_live()
        send_single_click(hwnd,proposal.point)
        # After input: no exception should make the executor retry the click.
        # Capture only the same approved window; never inspect a new dialog.
        fraction = None
        observed = None
        # Read-only recovery: never replay an issued click. Generic windows
        # retain conservative pixel evidence; known contracts get bounded polls.
        for delay in ((.4, .7, 1.0) if baseline is not None else (.4,)):
            try:
                sleep(delay)
                assert_action_live()
                after = self._capture(hwnd,pid,title)
                fraction = max(fraction or 0.0, change_fraction(before,after))
                if baseline is not None and not after.occlusions:
                    observed = read_counter(self._recognize(after))
                    self.screenshot.verify_ocr_capture(hwnd,pid,title,after)
                    if observed == baseline + 1:
                        return VisualClickResult(screen_change="changed" if fraction>=.005 else "unchanged",
                            change_fraction=fraction, verified=True, verification_method="ocr_counter_increment",
                            before_value=baseline, after_value=observed,
                            message=f"One visual click issued; diagnostic counter observed changing from {baseline} to {observed}.")
                    if observed is not None and observed != baseline:
                        break  # unexpected transition; never click again
            except Exception:
                break
        state = "unavailable" if fraction is None else "changed" if fraction>=.005 else "unchanged"
        return VisualClickResult(screen_change=state, change_fraction=fraction,
            before_value=baseline, after_value=observed,
            message="Windows accepted one visual click. " + {"changed":"A visible screen change was observed.","unchanged":"No significant same-window pixel change was observed.","unavailable":"The same-window after-state could not be measured."}[state] + " The requested application outcome is not independently verified. No automatic repeat was attempted.")
