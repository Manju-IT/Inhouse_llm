"""Adapter for Visual Studio Code.

VS Code is an Electron app. Its UIA tree is deep and mostly Chromium
internals — not very useful. The adapter surfaces a small set of controls
(the command palette input, editor tabs, sidebar items) and lets the
agent rely on keyboard shortcuts (Ctrl+P, Ctrl+Shift+P, etc.) for
everything else.
"""

from __future__ import annotations

from ...database.enums import DesktopControlRole
from ..contracts import ControlInfo, WindowInfo
from ..uia import _control_info_from_wrapper, _supported_patterns
from .base import Adapter


_VSCODE_PROCESSES = {"code.exe", "code - insiders.exe"}


class VSCodeAdapter(Adapter):
    name = "vscode"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        proc = (window_info.process_name or "").lower()
        if proc in _VSCODE_PROCESSES:
            return True
        title = (window_info.title or "").lower()
        if "visual studio code" in title:
            return True
        return False

    def observe(self, root) -> tuple[str, list[ControlInfo]] | None:
        wrappers_to_keep: list[tuple[object, tuple[str, ...]]] = []
        stack: list[tuple[object, int]] = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            if current is not root:
                try:
                    info = current.element_info
                    control_type = str(getattr(info, "control_type", "") or "")
                    name = str(getattr(info, "name", "") or "")
                except Exception:
                    control_type = ""
                    name = ""
                from ..uia import _role_from_control_type  # noqa: PLC0415
                role = _role_from_control_type(control_type)

                keep = False
                # Command palette / search input.
                if role == DesktopControlRole.EDIT and name:
                    keep = True
                # Editor tabs (tab items with file names).
                if role == DesktopControlRole.TABITEM and name:
                    keep = True
                # File tree items.
                if role == DesktopControlRole.TREEITEM and name:
                    keep = True
                # Activity bar buttons (Explorer, Search, Source Control, Run, Extensions).
                if role == DesktopControlRole.BUTTON and name.lower() in (
                    "explorer", "search", "source control", "run and debug",
                    "extensions", "accounts", "manage",
                ):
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


__all__ = ["VSCodeAdapter"]