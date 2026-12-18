"""Bounded UI Automation reading. No clipboard, keyboard, or full-document scraping."""
from time import monotonic
from ._win32 import get_foreground_window, get_window_pid
from .errors import DesktopForegroundError
from .safety import assert_not_protected
from .uia import _connect_window

_LABEL_ROLES = {"Text", "Button", "Hyperlink", "MenuItem", "TabItem", "ListItem", "TreeItem", "CheckBox", "RadioButton", "StatusBar", "HeaderItem", "DataItem"}


def collect_visible_text(root, max_chars, *, max_nodes=500, max_seconds=14):
    """May omit inaccessible/visual-only content; never read editable value patterns."""
    deadline = monotonic() + max_seconds
    stack = [(root, 0)]
    seen = set()
    parts = []
    chars = 0
    nodes = 0
    limited = False
    while stack:
        if nodes >= max_nodes or chars >= max_chars or monotonic() >= deadline:
            limited = True
            break
        node, depth = stack.pop()
        nodes += 1
        try:
            element = node.element_info.element
            # Fail closed for unknown password state and skip entire password subtree.
            if element.CurrentIsPassword or element.CurrentIsOffscreen:
                continue
            role = node.element_info.control_type
        except Exception:
            limited = True
            continue
        try:
            values = []
            if role in {"Edit", "Document", "Text"}:
                try:
                    ranges = node.iface_text.GetVisibleRanges()
                    for i in range(min(ranges.Length, 100)):
                        if monotonic() >= deadline:
                            limited = True
                            break
                        remaining = max_chars - chars
                        value = ranges.GetElement(i).GetText(remaining + 1)
                        if value:
                            values.append(value)
                            # Bound the intermediate data as well as final output.
                            if sum(map(len, values)) > remaining:
                                limited = True
                                break
                    if ranges.Length > 100:
                        limited = True
                except Exception:
                    if role in {"Edit", "Document"}:
                        limited = True
            if not values and role in _LABEL_ROLES:
                values = [node.element_info.name or ""]
            for value in values:
                value = value.strip()
                if not value or value in seen:
                    continue
                seen.add(value)
                remaining = max_chars - chars - (1 if parts else 0)
                if remaining <= 0:
                    limited = True
                    break
                if len(value) > remaining:
                    limited = True
                parts.append(value[:remaining])
                chars += len(parts[-1]) + (1 if len(parts) > 1 else 0)
        except Exception:
            limited = True
        if depth >= 10:
            limited = True
            continue
        try:
            children = node.children()
            if len(children) > max_nodes:
                limited = True
            stack.extend((child, depth + 1) for child in reversed(children[:max_nodes]))
        except Exception:
            limited = True
    return "\n".join(parts), limited


def read_visible_window_text_sync(settings, hwnd, max_chars):
    assert_not_protected(settings, hwnd)
    pid = get_window_pid(hwnd)
    if get_foreground_window() != hwnd:
        raise DesktopForegroundError()
    result = collect_visible_text(_connect_window(hwnd).wrapper_object(), max_chars)
    assert_not_protected(settings, hwnd)
    if get_foreground_window() != hwnd or get_window_pid(hwnd) != pid:
        raise DesktopForegroundError()
    return result
