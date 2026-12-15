"""Adapter for Windows File Explorer.

Class names:

- ``CabinetWClass`` — standard folder window (all Windows versions).
- ``ExploreWClass`` — legacy / IE-era file explorer (rare).

Process name: ``explorer.exe``.

The adapter filters out the noise-heavy tree pane and surfaces:

- The address bar (``Edit`` with ``AutomationId="1001"`` in most builds).
- The file list items (ListItems with ``LocalizedControlType`` names).
- The search box (``Edit`` near the top).
- Navigation buttons (``Back``, ``Forward``, ``Up``) by name.

It also caps the number of tree items surfaced — the "Folders" pane on
a well-populated machine has hundreds of them, which swamps the agent.
"""

from __future__ import annotations

from ...database.enums import DesktopControlRole
from ..contracts import ControlInfo, WindowInfo
from ..uia import _control_info_from_wrapper, _supported_patterns
from .base import Adapter
from ._helpers import collect_interesting_controls


_CABINET_CLASSES = {"CabinetWClass", "ExploreWClass"}
_MAX_TREE_ITEMS = 30


class FileExplorerAdapter(Adapter):
    name = "file_explorer"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _CABINET_CLASSES:
            return True
        if (
            window_info.process_name
            and window_info.process_name.lower() == "explorer.exe"
            and window_info.class_name
            and "explorer" in window_info.class_name.lower()
        ):
            return True
        return False

    def observe(self, root) -> tuple[str, list[ControlInfo]] | None:
        try:
            # Quick scan to confirm this looks like an Explorer window
            # (has a file list or address bar).
            tuples = collect_interesting_controls(
                root, max_depth=6, limit=600
            )
        except Exception:
            return None

        if not tuples:
            return None

        # Re-walk to collect the actual wrappers we want.
        wrappers_to_keep: list[tuple[object, tuple[str, ...]]] = []
        tree_item_count = 0

        stack: list[tuple[object, int]] = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            if current is not root:
                try:
                    info = current.element_info
                    control_type = str(getattr(info, "control_type", "") or "")
                    name = str(getattr(info, "name", "") or "")
                    aid = str(getattr(info, "automation_id", "") or "")
                except Exception:
                    control_type = ""
                    name = ""
                    aid = ""
                from ..uia import _role_from_control_type  # noqa: PLC0415
                role = _role_from_control_type(control_type)

                keep = False
                # Keep the address bar edit (AutomationId 1001 in Win10/11).
                if role == DesktopControlRole.EDIT and aid in ("1001", "1148"):
                    keep = True
                # Keep file-list items.
                if role == DesktopControlRole.LISTITEM and (name or aid):
                    keep = True
                # Keep nav buttons by name.
                if role == DesktopControlRole.BUTTON and name.lower() in (
                    "back", "forward", "up", "recent locations",
                    "previous locations",
                ):
                    keep = True
                # Keep tree items up to a cap.
                if role == DesktopControlRole.TREEITEM and (name or aid):
                    if tree_item_count < _MAX_TREE_ITEMS:
                        tree_item_count += 1
                        keep = True
                if keep:
                    wrappers_to_keep.append(
                        (current, _supported_patterns(current))
                    )
            if depth < 6:
                try:
                    children = list(current.children())
                except Exception:
                    children = []
                for child in reversed(children):
                    stack.append((child, depth + 1))

        if not wrappers_to_keep:
            return None

        controls: list[ControlInfo] = []
        occurrence_map: dict[tuple[str, str, str], int] = {}
        for idx, (wrapper, patterns) in enumerate(wrappers_to_keep):
            info = _control_info_from_wrapper(
                index=idx,
                occurrence=0,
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
                    index=info.index,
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
        return (self.name, controls)


__all__ = ["FileExplorerAdapter"]