"""Adapter for Windows Notepad (classic and Windows 11)."""

from __future__ import annotations

from ...database.enums import DesktopControlRole
from ..contracts import ControlInfo, WindowInfo
from ..uia import _control_info_from_wrapper, _supported_patterns
from .base import Adapter


_NOTEPAD_PROCESSES = {"notepad.exe", "notepad"}
_NOTEPAD_CLASSES = {"Notepad", "Notepad++"}


class NotepadAdapter(Adapter):
    name = "notepad"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _NOTEPAD_CLASSES:
            return True
        if window_info.process_name and window_info.process_name.lower() in _NOTEPAD_PROCESSES:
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
                # The main edit document.
                if role in (DesktopControlRole.EDIT, DesktopControlRole.DOCUMENT):
                    keep = True
                # Menu items (File, Edit, Format, View, Help).
                if role == DesktopControlRole.MENUITEM and name:
                    keep = True
                # Toolbar buttons ("New", "Open", "Save", etc.).
                if role == DesktopControlRole.BUTTON and name:
                    keep = True
                if keep:
                    wrappers_to_keep.append(
                        (current, _supported_patterns(current))
                    )
            if depth < 7:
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
        if not any(c.role in (DesktopControlRole.EDIT, DesktopControlRole.DOCUMENT) for c in controls):
            return None
        return (self.name, controls)


__all__ = ["NotepadAdapter"]