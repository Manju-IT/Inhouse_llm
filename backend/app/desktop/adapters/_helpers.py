"""Shared helpers for adapter control extraction."""

from __future__ import annotations

from ...database.enums import DesktopControlRole
from ..uia import _control_info_from_wrapper, _supported_patterns


_INTERESTING_ROLES = frozenset(
    {
        DesktopControlRole.BUTTON,
        DesktopControlRole.EDIT,
        DesktopControlRole.COMBOBOX,
        DesktopControlRole.CHECKBOX,
        DesktopControlRole.RADIO,
        DesktopControlRole.MENUITEM,
        DesktopControlRole.MENU,
        DesktopControlRole.TAB,
        DesktopControlRole.TABITEM,
        DesktopControlRole.TREEITEM,
        DesktopControlRole.LISTITEM,
        DesktopControlRole.TEXT,
    }
)


def collect_interesting_controls(
    root,
    *,
    max_depth: int = 6,
    limit: int = 300,
) -> list[tuple[str, str, str]]:
    """Walk the tree and return ``(role_value, name, automation_id)`` for
    controls a user might interact with. Used by adapters that want to
    filter without duplicating the DFS logic.
    """
    results: list[tuple[str, str, str]] = []
    stack: list[tuple[object, int]] = [(root, 0)]
    while stack and len(results) < limit:
        current, depth = stack.pop()
        if current is not root:
            try:
                info = current.element_info
                control_type = str(getattr(info, "control_type", "") or "")
                name = str(getattr(info, "name", "") or "")[:200]
                aid = str(getattr(info, "automation_id", "") or "")[:200]
            except Exception:
                control_type = ""
                name = ""
                aid = ""
            role = None
            try:
                from ..uia import _role_from_control_type  # noqa: PLC0415
                role = _role_from_control_type(control_type)
            except Exception:
                role = DesktopControlRole.OTHER
            if role in _INTERESTING_ROLES and (name or aid):
                results.append((role.value, name, aid))
        if depth < max_depth:
            try:
                children = list(current.children())
            except Exception:
                children = []
            for child in reversed(children):
                stack.append((child, depth + 1))
    return results


def extract_controls_from_wrappers(
    *,
    pairs: list[tuple[object, tuple[str, ...]]],
) -> list[ControlInfo]:
    """Build :class:`ControlInfo` objects from already-collected wrappers."""
    controls: list[ControlInfo] = []
    occurrence_map: dict[tuple[str, str, str], int] = {}
    for index, (wrapper, patterns) in enumerate(pairs):
        info = _control_info_from_wrapper(
            index=index,
            occurrence=0,  # placeholder, will be set below
            wrapper=wrapper,
            patterns=patterns,
        )
        if info is None:
            continue
        key = (info.role.value, info.name, info.automation_id)
        occurrence = occurrence_map.get(key, 0)
        occurrence_map[key] = occurrence + 1
        controls.append(
            ControlInfo(
                index=index,
                occurrence=occurrence,
                role=info.role,
                name=info.name,
                automation_id=info.automation_id,
                class_name=info.class_name,
                enabled=info.enabled,
                visible=info.visible,
                bounds=info.bounds,
                supported_patterns=info.supported_patterns,
                keyboard_shortcut=info.keyboard_shortcut,
                checked=info.checked,
                selected=info.selected,
            )
        )
    return controls