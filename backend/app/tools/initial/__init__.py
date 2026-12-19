"""Registration of all built-in tools.

Composes Phase 3 base tools, Phase 4 filesystem and document tools,
Phase 5 browser tools, Phase 6 integration tools, and Phase 7 desktop
tools. Idempotent — a tool already in the registry is skipped. Called
from the application lifespan.
"""

from __future__ import annotations

from ..browser import register_browser_tools
from ..desktop import register_desktop_tools
from ..documents import register_document_tools
from ..filesystem import register_filesystem_tools
from ..integrations import register_integration_tools
from ..registry import ToolRegistry
from ..federated import FederatedSearchTool
from ..integrations.discover import DiscoverAttachmentsTool
from .filesystem import (
    FileMetadataTool,
    ListApprovedRootsTool,
    ListDirectoryTool,
    OpenFileTool,
)
from .system_info import ListToolsTool, SystemDateTimeTool, SystemInfoTool
from .urls import OpenUrlTool


_INITIAL_TOOLS = (
    FederatedSearchTool,
    DiscoverAttachmentsTool,
    SystemDateTimeTool,
    SystemInfoTool,
    ListToolsTool,
    ListApprovedRootsTool,
    ListDirectoryTool,
    FileMetadataTool,
    OpenFileTool,
    OpenUrlTool,
)


def register_initial_tools(
    registry: ToolRegistry,
    *,
    integrations_enabled: bool = True,
    desktop_enabled: bool = True,
) -> int:
    count = 0
    for tool_cls in _INITIAL_TOOLS:
        if tool_cls.id in registry:
            continue
        registry.register(tool_cls)
        count += 1
    count += register_filesystem_tools(registry)
    count += register_document_tools(registry)
    count += register_browser_tools(registry)
    if integrations_enabled:
        count += register_integration_tools(registry)
    if desktop_enabled:
        count += register_desktop_tools(registry)
    return count


__all__ = [
    "register_initial_tools",
    "SystemDateTimeTool",
    "SystemInfoTool",
    "ListToolsTool",
    "ListApprovedRootsTool",
    "ListDirectoryTool",
    "FileMetadataTool",
    "OpenFileTool",
    "OpenUrlTool",
]