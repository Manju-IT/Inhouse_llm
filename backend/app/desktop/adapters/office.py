"""Adapters for Microsoft Office applications.

Office apps expose rich UIA trees but also have deep ribbon hierarchies
and dialog boxes that produce dozens of false-positive "Button" matches.
These adapters:

- Recognize Word, Excel, PowerPoint, and Outlook windows by class name
  and/or process name.
- Filter the tree to the ribbon, the document area, and the menu bar.
- Rely on keyboard shortcuts for most operations (Ctrl+S, Ctrl+F, etc.)
  because the ribbon is often more reliable via shortcut than via
  accessible name.
"""

from __future__ import annotations

from ...database.enums import DesktopControlRole
from ..contracts import ControlInfo, WindowInfo
from ..uia import _control_info_from_wrapper, _supported_patterns
from .base import Adapter


_WORD_PROCESSES = {"winword.exe", "winword"}
_WORD_CLASSES = {"OpusApp"}

_EXCEL_PROCESSES = {"excel.exe"}
_EXCEL_CLASSES = {"XLMAIN"}

_PPT_PROCESSES = {"powerpnt.exe", "powerpnt"}
_PPT_CLASSES = {"PPTFrameClass"}

_OUTLOOK_PROCESSES = {"outlook.exe"}
_OUTLOOK_CLASSES = {"rctrl_renwnd32"}


class _OfficeAdapterBase(Adapter):
    """Shared filtering logic for all Office apps.

    Office documents are exposed as Document controls (or Edit controls
    for legacy dialogs), ribbon buttons as Button controls with rich
    accessible names, and menus as MenuItem controls. We keep all three.
    """

    max_depth = 8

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
                    aid = str(getattr(info, "automation_id", "") or "")
                except Exception:
                    control_type = ""
                    name = ""
                    aid = ""
                from ..uia import _role_from_control_type  # noqa: PLC0415
                role = _role_from_control_type(control_type)

                keep = False
                if role in (DesktopControlRole.DOCUMENT, DesktopControlRole.EDIT):
                    keep = True
                if role == DesktopControlRole.BUTTON and (name or aid):
                    keep = True
                if role in (
                    DesktopControlRole.MENUITEM,
                    DesktopControlRole.TABITEM,
                    DesktopControlRole.LISTITEM,
                ) and (name or aid):
                    keep = True
                if role == DesktopControlRole.COMBOBOX and (name or aid):
                    keep = True
                if keep:
                    wrappers_to_keep.append(
                        (current, _supported_patterns(current))
                    )
            if depth < self.max_depth:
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


class WordAdapter(_OfficeAdapterBase):
    name = "word"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _WORD_CLASSES:
            return True
        proc = (window_info.process_name or "").lower()
        return proc in _WORD_PROCESSES


class ExcelAdapter(_OfficeAdapterBase):
    name = "excel"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _EXCEL_CLASSES:
            return True
        proc = (window_info.process_name or "").lower()
        return proc in _EXCEL_PROCESSES


class PowerPointAdapter(_OfficeAdapterBase):
    name = "powerpoint"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _PPT_CLASSES:
            return True
        proc = (window_info.process_name or "").lower()
        return proc in _PPT_PROCESSES


class OutlookAdapter(_OfficeAdapterBase):
    name = "outlook_desktop"

    @classmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        if window_info.class_name in _OUTLOOK_CLASSES:
            return True
        proc = (window_info.process_name or "").lower()
        return proc in _OUTLOOK_PROCESSES


__all__ = [
    "WordAdapter",
    "ExcelAdapter",
    "PowerPointAdapter",
    "OutlookAdapter",
]