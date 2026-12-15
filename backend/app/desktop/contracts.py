"""Typed dataclasses for the desktop subsystem.

These are the only types exchanged between the manager, the tools, and
the API layer. They are independent of ``pywinauto``; the manager
converts pywinauto objects into these shapes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..database.enums import (
    DesktopAppSource,
    DesktopControlRole,
    DesktopInteractionKind,
    DesktopWindowState,
)


@dataclass(frozen=True)
class InstalledApplication:
    app_id: str
    display_name: str
    source: DesktopAppSource
    launch_target: str
    launch_arguments: str | None = None
    working_directory: str | None = None
    executable_path: str | None = None
    icon_path: str | None = None
    publisher: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class RunningProcess:
    pid: int
    name: str
    executable_path: str | None
    window_count: int
    is_foreground: bool = False


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str
    process_id: int
    process_name: str | None
    class_name: str | None
    is_active: bool
    is_visible: bool
    state: DesktopWindowState
    bounds: tuple[int, int, int, int] | None
    is_protected: bool = False


@dataclass(frozen=True)
class ControlInfo:
    """A single UI Automation control captured in an observation.

    ``index`` is the position within the observation's flat control
    list, starting at 0. ``occurrence`` disambiguates controls that
    share the same ``(role, name, automation_id)`` tuple — it is the
    ordinal of this control among controls with the same triple, in
    observation order. The interaction layer uses both to re-resolve a
    specific control even if the tree order shifted.

    ``checked`` and ``selected`` are only populated for controls whose
    role implies those states (checkbox/radio and listitem/treeitem/
    tabitem respectively). They are ``None`` for all other roles.
    """

    index: int
    role: DesktopControlRole
    name: str
    automation_id: str
    class_name: str
    enabled: bool
    visible: bool
    bounds: tuple[int, int, int, int] | None
    supported_patterns: tuple[str, ...] = ()
    keyboard_shortcut: str | None = None
    occurrence: int = 0
    checked: bool | None = None
    selected: bool | None = None


@dataclass(frozen=True)
class WindowObservation:
    observation_id: str
    window_handle: int
    window_title: str
    process_name: str | None
    captured_at: datetime
    controls: list[ControlInfo] = field(default_factory=list)
    truncated: bool = False
    tree_depth: int = 0
    adapter: str | None = None


@dataclass(frozen=True)
class DesktopActionResult:
    ok: bool
    kind: DesktopInteractionKind
    message: str = ""
    window_handle: int | None = None
    observation: WindowObservation | None = None
    error_code: str | None = None