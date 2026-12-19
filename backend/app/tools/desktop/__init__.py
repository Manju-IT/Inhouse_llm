"""Desktop tools (Phase 7).

Twenty-seven tools grouped by concern. Every tool gates on the
``enable_desktop_automation`` feature flag (via the shared helpers) and
additionally on capability-specific availability (UIA, PyAutoGUI,
screenshot, clipboard) so the planner's catalog stays truthful even
when individual subsystems are missing.
"""

from __future__ import annotations

from ..registry import ToolRegistry
from .compound import CompoundDesktopTool
from .semantic import PrepareActionTool, ExecutePreparedActionTool, InspectControlsTool
from .discovery import ListInstalledAppsTool, ListRunningAppsTool
from .fallback import MouseClickTool, TypeTextTool
from .interaction import (
    ClickControlTool,
    CollapseControlTool,
    ExpandControlTool,
    InvokeControlTool,
    ReadTextTool,
    ScrollControlTool,
    SelectItemTool,
    SendKeysTool,
    SetTextTool,
)
from .launcher import (
    LaunchAppTool,
    LaunchNamedAppTool,
    LaunchExecutableTool,
    OpenPathTool,
)
from .named import SwitchNamedWindowTool, ReadWindowTextTool, OpenNamedWindowTool
from .misc import (
    ClipboardReadTool,
    ClipboardWriteTool,
    EmergencyStopTool,
    ScreenshotTool,
)
from .observation import FindControlsTool, ObserveWindowTool
from .windows import (
    ActivateWindowTool,
    CloseWindowTool,
    GetActiveWindowTool,
    ListWindowsTool,
    SetWindowStateTool,
)


_DESKTOP_TOOLS = (
    CompoundDesktopTool,
    InspectControlsTool,
    PrepareActionTool,
    ExecutePreparedActionTool,
    SwitchNamedWindowTool,
    OpenNamedWindowTool,
    ReadWindowTextTool,
    ListInstalledAppsTool,
    ListRunningAppsTool,
    LaunchAppTool,
    LaunchNamedAppTool,
    LaunchExecutableTool,
    OpenPathTool,
    ListWindowsTool,
    GetActiveWindowTool,
    ActivateWindowTool,
    SetWindowStateTool,
    CloseWindowTool,
    ObserveWindowTool,
    FindControlsTool,
    ClickControlTool,
    InvokeControlTool,
    SetTextTool,
    ReadTextTool,
    SelectItemTool,
    ExpandControlTool,
    CollapseControlTool,
    ScrollControlTool,
    SendKeysTool,
    MouseClickTool,
    TypeTextTool,
    ScreenshotTool,
    ClipboardReadTool,
    ClipboardWriteTool,
    EmergencyStopTool,
)


def register_desktop_tools(registry: ToolRegistry) -> int:
    count = 0
    for cls in _DESKTOP_TOOLS:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count


__all__ = [
    "register_desktop_tools",
    "InspectControlsTool",
    "PrepareActionTool",
    "ExecutePreparedActionTool",
    "SwitchNamedWindowTool",
    "OpenNamedWindowTool",
    "ReadWindowTextTool",
    "ListInstalledAppsTool",
    "ListRunningAppsTool",
    "LaunchAppTool",
    "LaunchExecutableTool",
    "OpenPathTool",
    "ListWindowsTool",
    "GetActiveWindowTool",
    "ActivateWindowTool",
    "SetWindowStateTool",
    "CloseWindowTool",
    "ObserveWindowTool",
    "FindControlsTool",
    "ClickControlTool",
    "InvokeControlTool",
    "SetTextTool",
    "ReadTextTool",
    "SelectItemTool",
    "ExpandControlTool",
    "CollapseControlTool",
    "ScrollControlTool",
    "SendKeysTool",
    "MouseClickTool",
    "TypeTextTool",
    "ScreenshotTool",
    "ClipboardReadTool",
    "ClipboardWriteTool",
    "EmergencyStopTool",
]