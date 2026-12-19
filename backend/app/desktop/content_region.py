"""Best-effort selection of a unique, large, visible document/editor region.

No application-specific lookup, no password controls, no hidden text.
If unavailable or ambiguous, OCR can use the full foreground window.
"""
from time import monotonic
from .screenshot import Bounds, contains, intersection
from ._win32 import get_extended_frame_bounds, get_foreground_window, get_window_pid
from .safety import assert_not_protected
from .uia import _connect_window


def choose_content_region(window: Bounds, candidates: list[Bounds]) -> Bounds | None:
    area = (window[2]-window[0])*(window[3]-window[1])
    if area <= 0:
        return None
    valid = []
    for box in candidates:
        clipped = intersection(window, box)
        if not clipped:
            continue
        w,h = clipped[2]-clipped[0],clipped[3]-clipped[1]
        if w*h >= area*.18 and w >= (window[2]-window[0])*.35 and h >= (window[3]-window[1])*.25:
            valid.append(clipped)
    unique = sorted(set(valid), key=lambda b: -((b[2]-b[0])*(b[3]-b[1])))
    if not unique:
        return None
    largest = unique[0]
    # Multiple disjoint document panes are ambiguous; do not arbitrarily choose.
    if any(not contains(largest, other) for other in unique[1:]):
        return None
    return largest


def content_region_sync(settings, window, *, max_nodes=400, max_seconds=2.5):
    hwnd = window.handle
    assert_not_protected(settings, hwnd)
    if get_foreground_window() != hwnd or get_window_pid(hwnd) != window.process_id:
        return None
    bounds = get_extended_frame_bounds(hwnd)
    if not bounds:
        return None
    deadline = monotonic()+max_seconds
    root = _connect_window(hwnd).wrapper_object()
    stack = [(root, 0)]
    candidates = []
    visited = 0
    while stack and visited < max_nodes and monotonic() < deadline:
        node, depth = stack.pop()
        visited += 1
        try:
            info = node.element_info
            native = info.element
            if native.CurrentIsPassword or native.CurrentIsOffscreen:
                continue
            if info.control_type in {"Document", "Edit"}:
                r = info.rectangle
                candidates.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
            if depth < 12:
                children = node.children()
                stack.extend((child,depth+1) for child in reversed(children[:max_nodes]))
        except Exception:
            continue
    if stack or get_foreground_window() != hwnd or get_window_pid(hwnd) != window.process_id:
        return None
    assert_not_protected(settings, hwnd)
    return choose_content_region(bounds, candidates)
