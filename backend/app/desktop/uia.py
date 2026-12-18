"""UI Automation observer and control registry.

Provides observation of a window's control tree via pywinauto's UIA
backend, an observation-scoped registry of controls, and a re-resolution
helper for the interaction layer.

COM initialization
------------------
The ``*_sync`` functions assume COM has already been initialized on the
calling thread. The manager (Part 4) wraps each call in
``asyncio.to_thread`` with :func:`co_initialize` / :func:`co_uninitialize`
around it. Calling these functions without COM initialized on the thread
will raise a pywinauto / comtypes error, which propagates as a structured
``DesktopActionError`` from the interaction layer.

Element addressing
------------------
Every control is addressed by ``(window_handle, observation_id,
control_index)``. A new observation on the same window invalidates
previous observations — the registry keeps at most
``MAX_OBSERVATIONS_PER_WINDOW`` per window and marks older ones as stale.
Resolution uses both ``role`` and ``occurrence`` so controls with
identical ``(name, automation_id)`` are still distinguishable.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from ..config import Settings
from ..database.enums import DesktopControlRole
from ._win32 import is_available, get_window_pid, process_name_for_pid
from .contracts import ControlInfo, WindowObservation
from .errors import (
    DesktopActionError,
    DesktopNotAvailableError,
    DesktopStaleControlError,
    DesktopWindowNotFoundError,
)


logger = logging.getLogger(__name__)


# --- Lazy pywinauto import -------------------------------------------

_UIA_BACKEND_AVAILABLE = False
_Desktop = None  # pywinauto.Desktop class, when available
try:  # pragma: no branch
    from pywinauto import Desktop as _Desktop  # type: ignore
    # Force the UIA backend to load its COM wrapper.
    from pywinauto.controls.uiawrapper import UIAWrapper  # noqa: F401
    _UIA_BACKEND_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful degradation
    _UIA_BACKEND_AVAILABLE = False


# --- Constants -------------------------------------------------------

MAX_OBSERVATIONS_PER_WINDOW = 4
_MAX_NAME_LEN = 200
_MAX_ID_LEN = 200
_MAX_CLASS_LEN = 200

_CONTROL_TYPE_MAP: dict[str, DesktopControlRole] = {
    "Button": DesktopControlRole.BUTTON,
    "SplitButton": DesktopControlRole.BUTTON,
    "Hyperlink": DesktopControlRole.BUTTON,
    "Edit": DesktopControlRole.EDIT,
    "Document": DesktopControlRole.EDIT,
    "ComboBox": DesktopControlRole.COMBOBOX,
    "CheckBox": DesktopControlRole.CHECKBOX,
    "RadioButton": DesktopControlRole.RADIO,
    "MenuItem": DesktopControlRole.MENUITEM,
    "Menu": DesktopControlRole.MENU,
    "MenuBar": DesktopControlRole.MENU,
    "Tab": DesktopControlRole.TAB,
    "TabItem": DesktopControlRole.TABITEM,
    "Tree": DesktopControlRole.TREE,
    "TreeItem": DesktopControlRole.TREEITEM,
    "List": DesktopControlRole.LIST,
    "ListItem": DesktopControlRole.LISTITEM,
    "Text": DesktopControlRole.TEXT,
    "Window": DesktopControlRole.WINDOW,
    "Pane": DesktopControlRole.PANE,
    "Group": DesktopControlRole.PANE,
    "ToolBar": DesktopControlRole.TOOLBAR,
    "StatusBar": DesktopControlRole.STATUSBAR,
}

_ADAPTER_HOOK = Callable[
    [object], "tuple[str, list[ControlInfo]] | None"
]


# --- Availability ----------------------------------------------------


def is_uia_available() -> tuple[bool, str | None]:
    if not is_available():
        return False, "pywin32 is not installed or platform is not Windows."
    if not _UIA_BACKEND_AVAILABLE:
        return (
            False,
            "pywinauto UIA backend is not available. Install pywinauto "
            "and its dependencies (comtypes).",
        )
    return True, None


# --- Registry --------------------------------------------------------


@dataclass
class _StoredObservation:
    observation_id: str
    controls: list[ControlInfo]
    captured_at: datetime


class ObservationRegistry:
    """Thread-safe observation-scoped control registry."""

    def __init__(
        self, *, max_observations_per_window: int = MAX_OBSERVATIONS_PER_WINDOW
    ) -> None:
        self._lock = threading.Lock()
        self._max = max(1, int(max_observations_per_window))
        self._by_window: dict[int, OrderedDict[str, _StoredObservation]] = {}
        self._current_id: dict[int, str] = {}

    def record(self, hwnd: int, observation: WindowObservation) -> None:
        with self._lock:
            bucket = self._by_window.setdefault(hwnd, OrderedDict())
            bucket[observation.observation_id] = _StoredObservation(
                observation_id=observation.observation_id,
                controls=list(observation.controls),
                captured_at=observation.captured_at,
            )
            self._current_id[hwnd] = observation.observation_id
            while len(bucket) > self._max:
                bucket.popitem(last=False)

    def resolve(
        self, hwnd: int, observation_id: str, index: int
    ) -> ControlInfo:
        with self._lock:
            if self._current_id.get(hwnd) != observation_id:
                raise DesktopStaleControlError(
                    "The observation is stale. Re-observe the window "
                    "before acting on it."
                )
            bucket = self._by_window.get(hwnd)
            if bucket is None:
                raise DesktopStaleControlError(
                    "No observations recorded for this window."
                )
            stored = bucket.get(observation_id)
            if stored is None:
                raise DesktopStaleControlError(
                    "Observation was evicted from the registry."
                )
            if index < 0 or index >= len(stored.controls):
                raise DesktopActionError(
                    f"Control index {index} is out of range (0.."
                    f"{len(stored.controls) - 1}).",
                    code="control_index_out_of_range",
                )
            return stored.controls[index]

    def current_id(self, hwnd: int) -> str | None:
        with self._lock:
            return self._current_id.get(hwnd)

    def invalidate(self, hwnd: int) -> None:
        with self._lock:
            self._current_id.pop(hwnd, None)

    def forget(self, hwnd: int) -> None:
        with self._lock:
            self._by_window.pop(hwnd, None)
            self._current_id.pop(hwnd, None)

    def clear(self) -> None:
        with self._lock:
            self._by_window.clear()
            self._current_id.clear()


# --- Observation helpers ---------------------------------------------


def _connect_window(hwnd: int):
    """Return the UIA wrapper for the top-level window with ``hwnd``."""
    if not _UIA_BACKEND_AVAILABLE or _Desktop is None:
        raise DesktopNotAvailableError(
            "pywinauto UIA backend is not available."
        )
    try:
        desktop = _Desktop(backend="uia")
        wrapper = desktop.window(handle=int(hwnd))
        # Accessing ``element_info`` triggers the actual COM lookup.
        _ = wrapper.element_info
        return wrapper
    except Exception as exc:
        raise DesktopWindowNotFoundError(
            f"Could not connect to window {hwnd}: {type(exc).__name__}"
        ) from exc


def _supported_patterns(wrapper) -> tuple[str, ...]:
    """Return the UIA patterns supported by ``wrapper`` as short names."""
    patterns: list[str] = []
    for name in (
        "invoke",
        "value",
        "toggle",
        "selection_item",
        "selection",
        "expand_collapse",
        "scroll",
        "text",
        "range_value",
        "window",
    ):
        try:
            iface = getattr(wrapper, f"iface_{name}", None)
        except Exception:
            iface = None
        if iface is not None:
            patterns.append(name)
    return tuple(patterns)


def _role_from_control_type(control_type: str) -> DesktopControlRole:
    if not control_type:
        return DesktopControlRole.OTHER
    return _CONTROL_TYPE_MAP.get(control_type, DesktopControlRole.OTHER)


def _checked_state(wrapper) -> bool | None:
    """Return the toggle state for checkbox/radio, else ``None``."""
    try:
        iface = getattr(wrapper, "iface_toggle", None)
        if iface is None:
            return None
        # ToggleState: 0=Off, 1=On, 2=Indeterminate
        return int(iface.CurrentToggleState) == 1
    except Exception:
        return None


def _selected_state(wrapper) -> bool | None:
    """Return the selection state for list items, else ``None``."""
    try:
        iface = getattr(wrapper, "iface_selection_item", None)
        if iface is None:
            return None
        return bool(iface.CurrentIsSelected)
    except Exception:
        return None


def _control_info_from_wrapper(
    *,
    index: int,
    occurrence: int,
    wrapper,
    patterns: tuple[str, ...],
) -> ControlInfo | None:
    """Build a ControlInfo from a UIAWrapper. Returns ``None`` on failure."""
    try:
        info = wrapper.element_info
    except Exception:
        return None

    try:
        control_type = str(getattr(info, "control_type", "") or "")
    except Exception:
        control_type = ""
    try:
        name = str(getattr(info, "name", "") or "")[:_MAX_NAME_LEN]
    except Exception:
        name = ""
    try:
        automation_id = str(
            getattr(info, "automation_id", "") or ""
        )[:_MAX_ID_LEN]
    except Exception:
        automation_id = ""
    try:
        class_name = str(getattr(info, "class_name", "") or "")[:_MAX_CLASS_LEN]
    except Exception:
        class_name = ""
    try:
        enabled = bool(getattr(info, "enabled", False))
    except Exception:
        enabled = False
    try:
        visible_attr = getattr(info, "visible", None)
        visible = True if visible_attr is None else bool(visible_attr)
    except Exception:
        visible = True
    bounds: tuple[int, int, int, int] | None = None
    try:
        rect = getattr(info, "rectangle", None)
        if rect is not None:
            bounds = (
                int(rect.left),
                int(rect.top),
                int(rect.right),
                int(rect.bottom),
            )
    except Exception:
        bounds = None
    shortcut: str | None = None
    try:
        raw_shortcut = getattr(info, "accelerator_key", None)
        if raw_shortcut is not None:
            shortcut = str(raw_shortcut) or None
    except Exception:
        shortcut = None

    role = _role_from_control_type(control_type)
    checked = (
        _checked_state(wrapper)
        if role in (DesktopControlRole.CHECKBOX, DesktopControlRole.RADIO)
        else None
    )
    selected = (
        _selected_state(wrapper)
        if role in (
            DesktopControlRole.LISTITEM,
            DesktopControlRole.TREEITEM,
            DesktopControlRole.TABITEM,
        )
        else None
    )
    return ControlInfo(
        index=index,
        occurrence=occurrence,
        role=role,
        name=name,
        automation_id=automation_id,
        class_name=class_name,
        enabled=enabled,
        visible=visible,
        bounds=bounds,
        supported_patterns=patterns,
        keyboard_shortcut=shortcut,
        checked=checked,
        selected=selected,
    )


# --- Observation entry points ----------------------------------------


def observe_window_sync(
    hwnd: int,
    *,
    settings: Settings,
    registry: ObservationRegistry,
    max_depth: int | None = None,
    adapter_hook: _ADAPTER_HOOK | None = None,
) -> WindowObservation:
    """Capture the control tree of ``hwnd`` and record it.

    If ``adapter_hook`` is provided and recognizes the window, its
    curated control list is used instead of the generic traversal.
    Adapters (Part 4) handle File Explorer, Notepad, VS Code, and Office
    where the generic traversal produces low-quality results.

    Raises :class:`DesktopWindowNotFoundError` if the window does not
    exist, or :class:`DesktopNotAvailableError` if pywinauto is not
    installed.
    """
    available, reason = is_uia_available()
    if not available:
        raise DesktopNotAvailableError(reason or "UIA unavailable.")
    if max_depth is None:
        max_depth = 5

    root = _connect_window(hwnd)
    observation_id = uuid.uuid4().hex[:12]
    adapter_name: str | None = None
    controls: list[ControlInfo] = []
    truncated = False
    cap = settings.desktop_max_uia_elements

    if adapter_hook is not None:
        try:
            adapter_result = adapter_hook(root)
        except Exception:
            logger.exception(
                "desktop.uia.adapter_hook_failed", extra={"hwnd": hwnd}
            )
            adapter_result = None
        if adapter_result is not None:
            adapter_name, curated = adapter_result
            controls = list(curated)
            if len(controls) > cap:
                controls = controls[:cap]
                truncated = True
    else:
        # DFS traversal. Occurrence is computed per (role, name, automation_id).
        occurrence_map: dict[tuple[str, str, str], int] = {}
        stack: list[tuple[object, int]] = [(root, 0)]
        while stack and len(controls) < cap:
            current, depth = stack.pop()
            if current is not root:
                patterns = _supported_patterns(current)
                try:
                    info = current.element_info
                    control_type = str(getattr(info, "control_type", "") or "")
                    raw_name = str(getattr(info, "name", "") or "")
                    raw_aid = str(getattr(info, "automation_id", "") or "")
                except Exception:
                    control_type = ""
                    raw_name = ""
                    raw_aid = ""
                role = _role_from_control_type(control_type)
                key = (role.value, raw_name, raw_aid)
                occurrence = occurrence_map.get(key, 0)
                occurrence_map[key] = occurrence + 1
                info_obj = _control_info_from_wrapper(
                    index=len(controls),
                    occurrence=occurrence,
                    wrapper=current,
                    patterns=patterns,
                )
                if info_obj is not None:
                    if (
                        info_obj.name
                        or info_obj.automation_id
                        or info_obj.role != DesktopControlRole.OTHER
                    ):
                        controls.append(info_obj)
            if depth < max_depth:
                try:
                    children = list(current.children())
                except Exception:
                    children = []
                for child in reversed(children):
                    stack.append((child, depth + 1))
        if len(controls) >= cap:
            truncated = True

    try:
        window_title = str(root.window_text() or "")[:500]
    except Exception:
        window_title = ""

    observation = WindowObservation(
        observation_id=observation_id,
        window_handle=int(hwnd),
        window_title=window_title,
        process_name=process_name_for_pid(get_window_pid(hwnd)),
        captured_at=datetime.now(timezone.utc),
        controls=controls,
        truncated=truncated,
        tree_depth=max_depth,
        adapter=adapter_name,
    )
    registry.record(hwnd, observation)
    return observation


def find_controls_sync(
    hwnd: int,
    *,
    settings: Settings,
    registry: ObservationRegistry,
    role: DesktopControlRole | None = None,
    name_contains: str | None = None,
    automation_id: str | None = None,
    enabled_only: bool | None = None,
    limit: int = 100,
) -> tuple[str, list[ControlInfo]]:
    """Re-observe and return controls matching the filter.

    The returned ``observation_id`` supersedes any previous one for the
    window. Each control carries its original index in the full
    observation, so actions can use ``(observation_id, control.index)``.
    """
    obs = observe_window_sync(hwnd, settings=settings, registry=registry)
    needle = (name_contains or "").lower()
    matches: list[ControlInfo] = []
    for ctrl in obs.controls:
        if role is not None and ctrl.role != role:
            continue
        if needle and needle not in ctrl.name.lower():
            continue
        if automation_id is not None and ctrl.automation_id != automation_id:
            continue
        if enabled_only is not None and ctrl.enabled != enabled_only:
            continue
        matches.append(ctrl)
        if len(matches) >= limit:
            break
    return obs.observation_id, matches


# --- Resolution ------------------------------------------------------


def resolve_wrapper_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    registry: ObservationRegistry,
) -> tuple[ControlInfo, object]:
    """Re-resolve the UIA wrapper for a stored control.

    Returns ``(control_info, wrapper)``. Raises
    :class:`DesktopStaleControlError` when the control can no longer be
    found with the recorded properties — the DOM changed since the
    observation and the caller must re-observe.
    """
    info = registry.resolve(hwnd, observation_id, index)
    root = _connect_window(hwnd)

    # Walk the tree collecting matches for (role, name, automation_id).
    matches: list[object] = []
    stack: list[object] = [root]
    while stack:
        current = stack.pop()
        if current is not root:
            try:
                el = current.element_info
                control_type = str(getattr(el, "control_type", "") or "")
                raw_name = str(getattr(el, "name", "") or "")[:_MAX_NAME_LEN]
                raw_aid = str(getattr(el, "automation_id", "") or "")[:_MAX_ID_LEN]
            except Exception:
                control_type = ""
                raw_name = ""
                raw_aid = ""
            role = _role_from_control_type(control_type)
            if (
                role == info.role
                and raw_name == info.name
                and raw_aid == info.automation_id
            ):
                matches.append(current)
        try:
            children = list(current.children())
        except Exception:
            children = []
        for child in reversed(children):
            stack.append(child)

    if not matches:
        raise DesktopStaleControlError(
            "The control could not be found in the current window tree. "
            "The UI has changed — re-observe the window."
        )
    if info.occurrence >= len(matches):
        raise DesktopStaleControlError(
            "The control's occurrence index no longer matches — the UI "
            "has changed. Re-observe the window."
        )
    return info, matches[info.occurrence]


__all__ = [
    "ObservationRegistry",
    "find_controls_sync",
    "is_uia_available",
    "observe_window_sync",
    "resolve_wrapper_sync",
]