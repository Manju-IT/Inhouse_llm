"""UI Automation interaction layer.

Nine actions, each following the same pattern:

1. Check UIA availability.
2. Optionally verify the window is in the foreground (for actions that
   simulate input: click, send_keys).
3. Resolve the target control wrapper from an observation-scoped
   reference (see :mod:`app.desktop.uia`).
4. Execute the UIA pattern.
5. Re-observe the window (state-changing actions only) and return a
   :class:`DesktopActionResult` with the fresh observation.

All functions are synchronous and assume COM has been initialized on the
calling thread. The manager (Part 4) wraps each in ``asyncio.to_thread``
with COM init/uninit around the call.
"""

from __future__ import annotations

import logging
from typing import Callable

from ..config import Settings
from ..database.enums import DesktopControlRole, DesktopInteractionKind
from ._win32 import get_foreground_window
from .contracts import ControlInfo, DesktopActionResult, WindowObservation
from .errors import (
    DesktopActionError,
    DesktopForegroundError,
    DesktopNotAvailableError,
    DesktopStaleControlError,
)
from .uia import (
    ObservationRegistry,
    is_uia_available,
    observe_window_sync,
    resolve_wrapper_sync,
)


logger = logging.getLogger(__name__)


# --- Common helpers --------------------------------------------------


def _assert_foreground(hwnd: int, settings: Settings) -> None:
    """Verify ``hwnd`` is the foreground window when required by settings."""
    if not settings.desktop_foreground_required:
        return
    current = get_foreground_window()
    if int(current) != int(hwnd):
        raise DesktopForegroundError(
            f"Window {hwnd} is not the foreground window "
            f"(foreground is {current}). Bring the window to the front "
            f"and retry."
        )


def _post_action_observe(
    hwnd: int,
    settings: Settings,
    registry: ObservationRegistry,
) -> WindowObservation | None:
    """Re-observe after a state-changing action. Failures return ``None``."""
    try:
        return observe_window_sync(hwnd, settings=settings, registry=registry)
    except Exception:
        logger.exception("desktop.interaction.post_observe_failed")
        return None


def _ok(
    kind: DesktopInteractionKind,
    message: str,
    hwnd: int,
    observation: WindowObservation | None,
) -> DesktopActionResult:
    return DesktopActionResult(
        ok=True,
        kind=kind,
        message=message,
        window_handle=hwnd,
        observation=observation,
        error_code=None,
    )


def _fail(
    kind: DesktopInteractionKind,
    code: str,
    message: str,
    hwnd: int,
) -> DesktopActionResult:
    return DesktopActionResult(
        ok=False,
        kind=kind,
        message=message[:1000],
        window_handle=hwnd,
        observation=None,
        error_code=code,
    )


def _execute_uia_action(
    *,
    hwnd: int,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
    kind: DesktopInteractionKind,
    action_label: str,
    action_fn: Callable[[object, ControlInfo], None],
    require_foreground: bool = False,
    reobserve: bool = True,
) -> DesktopActionResult:
    """Shared wrapper for control-scoped UIA actions."""
    available, reason = is_uia_available()
    if not available:
        return _fail(
            kind, "desktop_not_available", reason or "UIA unavailable.", hwnd
        )
    try:
        if require_foreground:
            _assert_foreground(hwnd, settings)
        control_info, wrapper = resolve_wrapper_sync(
            hwnd,
            observation_id=observation_id,
            index=index,
            registry=registry,
        )
        action_fn(wrapper, control_info)
    except DesktopForegroundError as exc:
        return _fail(kind, exc.code, exc.message, hwnd)
    except DesktopStaleControlError as exc:
        return _fail(kind, exc.code, exc.message, hwnd)
    except DesktopNotAvailableError as exc:
        return _fail(kind, exc.code, exc.message, hwnd)
    except DesktopActionError as exc:
        return _fail(kind, exc.code, exc.message, hwnd)
    except Exception as exc:
        return _fail(
            kind,
            f"{kind.value}_failed",
            f"{type(exc).__name__}: {exc}",
            hwnd,
        )
    obs = _post_action_observe(hwnd, settings, registry) if reobserve else None
    return _ok(kind, action_label, hwnd, obs)


# --- Click -----------------------------------------------------------


def click_control_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Simulate a mouse click at the control's position.

    Requires the window to be in the foreground — ``click_input`` uses
    system-wide input which goes to whatever is in front.
    """

    def _action(wrapper, info):
        wrapper.click_input()

    return _execute_uia_action(
        hwnd=hwnd,
        observation_id=observation_id,
        index=index,
        settings=settings,
        registry=registry,
        kind=DesktopInteractionKind.CLICK,
        action_label="Clicked control",
        action_fn=_action,
        require_foreground=True,
    )


# --- Invoke ----------------------------------------------------------


def invoke_control_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Invoke the control's default action via UIA InvokePattern.

    Does not require foreground — InvokePattern is programmatic.
    """

    def _action(wrapper, info):
        if "invoke" not in info.supported_patterns:
            raise DesktopActionError(
                "Control does not support the Invoke pattern.",
                code="no_invoke_pattern",
            )
        wrapper.invoke()

    return _execute_uia_action(
        hwnd=hwnd,
        observation_id=observation_id,
        index=index,
        settings=settings,
        registry=registry,
        kind=DesktopInteractionKind.INVOKE,
        action_label="Invoked control",
        action_fn=_action,
        require_foreground=False,
    )


# --- Set text --------------------------------------------------------


def set_text_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    text: str,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Set the control's value via UIA ValuePattern.

    Does not fire keyboard events — use ``type_text`` (PyAutoGUI
    fallback) for controls that need keyboard validation.
    """

    def _action(wrapper, info):
        iface = getattr(wrapper, "iface_value", None)
        if iface is None:
            raise DesktopActionError(
                "Control does not support the Value pattern.",
                code="no_value_pattern",
            )
        try:
            iface.SetValue(text)
        except Exception as exc:
            raise DesktopActionError(
                f"ValuePattern.SetValue failed: {type(exc).__name__}",
                code="set_value_failed",
            ) from exc

    return _execute_uia_action(
        hwnd=hwnd,
        observation_id=observation_id,
        index=index,
        settings=settings,
        registry=registry,
        kind=DesktopInteractionKind.SET_TEXT,
        action_label=f"Set text ({len(text)} chars)",
        action_fn=_action,
        require_foreground=False,
    )


# --- Read text -------------------------------------------------------


def _read_text_from_wrapper(wrapper) -> str:
    """Extract text from a control via the best available UIA pattern."""
    # TextPattern — most complete, works for documents and edits.
    try:
        iface_text = getattr(wrapper, "iface_text", None)
        if iface_text is not None:
            text = iface_text.DocumentRange.GetText(-1)
            if isinstance(text, str) and text:
                return text
    except Exception:
        pass
    # ValuePattern — works for edit controls.
    try:
        iface_value = getattr(wrapper, "iface_value", None)
        if iface_value is not None:
            value = iface_value.CurrentValue
            if isinstance(value, str) and value:
                return value
    except Exception:
        pass
    # Fallback: window_text returns the name or value depending on control.
    try:
        text = wrapper.window_text()
        return str(text) if text else ""
    except Exception:
        return ""


def read_text_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
    max_chars: int = 20_000,
) -> tuple[str, bool]:
    """Read the text content of a control.

    Read-only — no state change, no re-observation. Returns
    ``(text, truncated)``.
    """
    available, reason = is_uia_available()
    if not available:
        raise DesktopNotAvailableError(reason or "UIA unavailable.")
    _, wrapper = resolve_wrapper_sync(
        hwnd,
        observation_id=observation_id,
        index=index,
        registry=registry,
    )
    text = _read_text_from_wrapper(wrapper)
    truncated = len(text) > max_chars
    return (text[:max_chars] if truncated else text), truncated


# --- Select item -----------------------------------------------------


def _find_child_by_name(wrapper, name: str, *, limit: int = 500):
    """Find a descendant whose accessible name matches ``name`` (case-insensitive)."""
    needle = name.lower()
    try:
        descendants = list(wrapper.descendants())
    except Exception:
        return None
    for i, desc in enumerate(descendants):
        if i >= limit:
            return None
        try:
            el = desc.element_info
            raw_name = str(getattr(el, "name", "") or "")
            if raw_name.lower() == needle:
                return desc
        except Exception:
            continue
    return None


def select_item_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    item: str,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Select an item within the control.

    Two modes:

    - **Container + item**: the control is a container (ComboBox, List,
      Tree). The item is found by name within the container's subtree.
      If the container supports ExpandCollapsePattern, it is expanded
      first and collapsed afterwards.
    - **Direct item**: the control is itself a list/tree/tab item and
      its name matches ``item``. Selection is applied directly.

    Both modes use SelectionItemPattern.Select(). Fails if the pattern
    is not supported.
    """
    available, reason = is_uia_available()
    if not available:
        return _fail(
            DesktopInteractionKind.SELECT_ITEM,
            "desktop_not_available",
            reason or "UIA unavailable.",
            hwnd,
        )
    try:
        control_info, wrapper = resolve_wrapper_sync(
            hwnd,
            observation_id=observation_id,
            index=index,
            registry=registry,
        )

        # Mode 2: direct item.
        if (
            control_info.role
            in (
                DesktopControlRole.LISTITEM,
                DesktopControlRole.TREEITEM,
                DesktopControlRole.TABITEM,
            )
            and control_info.name.lower() == item.lower()
        ):
            iface = getattr(wrapper, "iface_selection_item", None)
            if iface is None:
                return _fail(
                    DesktopInteractionKind.SELECT_ITEM,
                    "no_selection_item_pattern",
                    "Item does not support SelectionItemPattern.",
                    hwnd,
                )
            iface.Select()
            obs = _post_action_observe(hwnd, settings, registry)
            return _ok(
                DesktopInteractionKind.SELECT_ITEM,
                f"Selected item '{item}'",
                hwnd,
                obs,
            )

        # Mode 1: container + item.
        expanded = False
        if "expand_collapse" in control_info.supported_patterns:
            try:
                wrapper.iface_expand_collapse.Expand()
                expanded = True
            except Exception:
                expanded = False

        target = _find_child_by_name(wrapper, item)
        if target is None:
            if expanded:
                try:
                    wrapper.iface_expand_collapse.Collapse()
                except Exception:
                    pass
            return _fail(
                DesktopInteractionKind.SELECT_ITEM,
                "item_not_found",
                f"Item '{item}' not found in the control.",
                hwnd,
            )

        iface = getattr(target, "iface_selection_item", None)
        if iface is None:
            if expanded:
                try:
                    wrapper.iface_expand_collapse.Collapse()
                except Exception:
                    pass
            return _fail(
                DesktopInteractionKind.SELECT_ITEM,
                "no_selection_item_pattern",
                f"Item '{item}' does not support SelectionItemPattern.",
                hwnd,
            )
        iface.Select()

        if expanded:
            try:
                wrapper.iface_expand_collapse.Collapse()
            except Exception:
                pass

        obs = _post_action_observe(hwnd, settings, registry)
        return _ok(
            DesktopInteractionKind.SELECT_ITEM,
            f"Selected item '{item}'",
            hwnd,
            obs,
        )
    except DesktopActionError as exc:
        return _fail(DesktopInteractionKind.SELECT_ITEM, exc.code, exc.message, hwnd)
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.SELECT_ITEM,
            "select_item_failed",
            f"{type(exc).__name__}: {exc}",
            hwnd,
        )


# --- Expand / collapse -----------------------------------------------


def expand_control_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Expand a tree, tree-item, menu, or combo box."""

    def _action(wrapper, info):
        if "expand_collapse" not in info.supported_patterns:
            raise DesktopActionError(
                "Control does not support the ExpandCollapse pattern.",
                code="no_expand_collapse_pattern",
            )
        wrapper.iface_expand_collapse.Expand()

    return _execute_uia_action(
        hwnd=hwnd,
        observation_id=observation_id,
        index=index,
        settings=settings,
        registry=registry,
        kind=DesktopInteractionKind.EXPAND,
        action_label="Expanded control",
        action_fn=_action,
    )


def collapse_control_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Collapse a tree, tree-item, menu, or combo box."""

    def _action(wrapper, info):
        if "expand_collapse" not in info.supported_patterns:
            raise DesktopActionError(
                "Control does not support the ExpandCollapse pattern.",
                code="no_expand_collapse_pattern",
            )
        wrapper.iface_expand_collapse.Collapse()

    return _execute_uia_action(
        hwnd=hwnd,
        observation_id=observation_id,
        index=index,
        settings=settings,
        registry=registry,
        kind=DesktopInteractionKind.COLLAPSE,
        action_label="Collapsed control",
        action_fn=_action,
    )


# --- Scroll ----------------------------------------------------------


def scroll_control_sync(
    hwnd: int,
    *,
    observation_id: str,
    index: int,
    direction: str = "down",
    amount: int = 1,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Scroll a scrollable container via UIA ScrollPattern.

    ``direction`` is one of ``up`` / ``down`` / ``left`` / ``right``.
    ``amount`` is the number of small-increment scrolls to perform
    (1..100). Each increment is one call to ``ScrollPattern.Scroll`` —
    this maps to "one line" for vertically scrollable controls and to
    "one character" for horizontal, but the exact unit depends on the
    app.
    """
    available, reason = is_uia_available()
    if not available:
        return _fail(
            DesktopInteractionKind.SCROLL,
            "desktop_not_available",
            reason or "UIA unavailable.",
            hwnd,
        )
    if direction not in ("up", "down", "left", "right"):
        return _fail(
            DesktopInteractionKind.SCROLL,
            "invalid_direction",
            f"Unknown direction: {direction}",
            hwnd,
        )
    if amount < 1 or amount > 100:
        return _fail(
            DesktopInteractionKind.SCROLL,
            "invalid_amount",
            "amount must be between 1 and 100.",
            hwnd,
        )
    try:
        control_info, wrapper = resolve_wrapper_sync(
            hwnd,
            observation_id=observation_id,
            index=index,
            registry=registry,
        )
        if "scroll" not in control_info.supported_patterns:
            return _fail(
                DesktopInteractionKind.SCROLL,
                "no_scroll_pattern",
                "Control does not support the Scroll pattern.",
                hwnd,
            )
        iface = getattr(wrapper, "iface_scroll", None)
        if iface is None:
            return _fail(
                DesktopInteractionKind.SCROLL,
                "no_scroll_pattern",
                "Scroll pattern interface unavailable.",
                hwnd,
            )
        # ScrollPattern.Scroll(horizontal, vertical) — 0=none, 1=small, 2=large.
        h_inc = 0
        v_inc = 0
        if direction == "down":
            v_inc = 1
        elif direction == "up":
            v_inc = -1
        elif direction == "right":
            h_inc = 1
        else:
            h_inc = -1
        for _ in range(amount):
            iface.Scroll(h_inc, v_inc)
    except DesktopStaleControlError as exc:
        return _fail(DesktopInteractionKind.SCROLL, exc.code, exc.message, hwnd)
    except DesktopActionError as exc:
        return _fail(DesktopInteractionKind.SCROLL, exc.code, exc.message, hwnd)
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.SCROLL,
            "scroll_failed",
            f"{type(exc).__name__}: {exc}",
            hwnd,
        )
    obs = _post_action_observe(hwnd, settings, registry)
    return _ok(
        DesktopInteractionKind.SCROLL,
        f"Scrolled {direction} by {amount}",
        hwnd,
        obs,
    )


# --- Send keys -------------------------------------------------------


def send_keys_sync(
    hwnd: int,
    *,
    keys: str,
    settings: Settings,
    registry: ObservationRegistry,
) -> DesktopActionResult:
    """Send keyboard input to the window.

    ``keys`` uses pywinauto's key syntax: plain text plus ``{KEY}`` for
    named keys (``{ENTER}``, ``{TAB}``), ``^`` for Ctrl, ``%`` for Alt,
    ``+`` for Shift. For example ``"^a"`` selects all, ``"%{F4}"``
    closes the window, ``"{TAB}"`` moves to the next control.

    Requires the target window to be in the foreground.
    """
    available, reason = is_uia_available()
    if not available:
        return _fail(
            DesktopInteractionKind.SEND_KEYS,
            "desktop_not_available",
            reason or "UIA unavailable.",
            hwnd,
        )
    if not keys:
        return _fail(
            DesktopInteractionKind.SEND_KEYS,
            "empty_keys",
            "keys must be non-empty.",
            hwnd,
        )
    if len(keys) > 200:
        return _fail(
            DesktopInteractionKind.SEND_KEYS,
            "keys_too_long",
            "keys must be at most 200 characters.",
            hwnd,
        )
    try:
        _assert_foreground(hwnd, settings)
        # Import lazily so we do not require UIAWrapper at module load.
        from .uia import _connect_window  # noqa: PLC0415
        root = _connect_window(hwnd)
        root.type_keys(keys, pause=0.01)
    except DesktopForegroundError as exc:
        return _fail(DesktopInteractionKind.SEND_KEYS, exc.code, exc.message, hwnd)
    except DesktopActionError as exc:
        return _fail(DesktopInteractionKind.SEND_KEYS, exc.code, exc.message, hwnd)
    except Exception as exc:
        return _fail(
            DesktopInteractionKind.SEND_KEYS,
            "send_keys_failed",
            f"{type(exc).__name__}: {exc}",
            hwnd,
        )
    obs = _post_action_observe(hwnd, settings, registry)
    return _ok(
        DesktopInteractionKind.SEND_KEYS,
        f"Sent keys: {keys[:80]}",
        hwnd,
        obs,
    )


__all__ = [
    "click_control_sync",
    "collapse_control_sync",
    "expand_control_sync",
    "invoke_control_sync",
    "read_text_sync",
    "scroll_control_sync",
    "select_item_sync",
    "send_keys_sync",
    "set_text_sync",
]