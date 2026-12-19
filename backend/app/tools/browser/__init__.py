"""Browser tools (Phase 5).

Twenty-five tools grouped by concern. Every tool checks the feature
flag and the browser's availability in ``is_available`` so the planner
sees a truthful catalog even before the browser is launched.
"""

from __future__ import annotations

from ..registry import ToolRegistry
from .downloads import BrowserListDownloadsTool, BrowserOpenDownloadTool
from .extraction import (
    BrowserExtractLinksTool,
    BrowserExtractTablesTool,
    BrowserScreenshotTool,
)
from .interaction import (
    BrowserClickTool,
    BrowserFillTool,
    BrowserPressKeyTool,
    BrowserScrollTool,
    BrowserSelectTool,
    BrowserTypeTool,
)
from .launch import (
    BrowserCloseTool,
    BrowserLaunchTool,
    BrowserListSessionsTool,
)
from .navigation import (
    BrowserBackTool,
    BrowserForwardTool,
    BrowserNavigateTool,
    BrowserRefreshTool,
)
from .observation import (
    BrowserFindElementsTool,
    BrowserObserveTool,
    BrowserReadTextTool,
)
from .tabs import (
    BrowserCloseTabTool,
    BrowserListTabsTool,
    BrowserOpenTabTool,
    BrowserSwitchTabTool,
)


from .workflow import BrowserVisitTool

_BROWSER_TOOLS = (
    BrowserVisitTool,
    BrowserLaunchTool,
    BrowserCloseTool,
    BrowserListSessionsTool,
    BrowserListTabsTool,
    BrowserOpenTabTool,
    BrowserCloseTabTool,
    BrowserSwitchTabTool,
    BrowserNavigateTool,
    BrowserBackTool,
    BrowserForwardTool,
    BrowserRefreshTool,
    BrowserObserveTool,
    BrowserFindElementsTool,
    BrowserReadTextTool,
    BrowserClickTool,
    BrowserFillTool,
    BrowserTypeTool,
    BrowserSelectTool,
    BrowserPressKeyTool,
    BrowserScrollTool,
    BrowserExtractLinksTool,
    BrowserExtractTablesTool,
    BrowserScreenshotTool,
    BrowserListDownloadsTool,
    BrowserOpenDownloadTool,
)


def register_browser_tools(registry: ToolRegistry) -> int:
    count = 0
    for cls in _BROWSER_TOOLS:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count


__all__ = [
    "register_browser_tools",
    "BrowserLaunchTool",
    "BrowserCloseTool",
    "BrowserListSessionsTool",
    "BrowserListTabsTool",
    "BrowserOpenTabTool",
    "BrowserCloseTabTool",
    "BrowserSwitchTabTool",
    "BrowserNavigateTool",
    "BrowserBackTool",
    "BrowserForwardTool",
    "BrowserRefreshTool",
    "BrowserObserveTool",
    "BrowserFindElementsTool",
    "BrowserReadTextTool",
    "BrowserClickTool",
    "BrowserFillTool",
    "BrowserTypeTool",
    "BrowserSelectTool",
    "BrowserPressKeyTool",
    "BrowserScrollTool",
    "BrowserExtractLinksTool",
    "BrowserExtractTablesTool",
    "BrowserScreenshotTool",
    "BrowserListDownloadsTool",
    "BrowserOpenDownloadTool",
]