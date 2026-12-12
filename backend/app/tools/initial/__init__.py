"""Registration of all built-in tools.

Idempotent: a tool already in the registry is skipped. The registry
itself raises on duplicate ids, so calling ``register_all_tools`` twice
is safe. Called from the application lifespan.
"""

from __future__ import annotations

from ..documents import register_document_tools
from ..filesystem import register_filesystem_tools
from ..registry import ToolRegistry
from .filesystem import (
    FileMetadataTool,
    ListApprovedRootsTool,
    ListDirectoryTool,
    OpenFileTool,
)
from .system_info import ListToolsTool, SystemDateTimeTool, SystemInfoTool
from .urls import OpenUrlTool


_INITIAL_TOOLS = (
    SystemDateTimeTool,
    SystemInfoTool,
    ListToolsTool,
    ListApprovedRootsTool,
    ListDirectoryTool,
    FileMetadataTool,
    OpenFileTool,
    OpenUrlTool,
)


def register_initial_tools(registry: ToolRegistry) -> int:
    """Register Phase 3 base tools and Phase 4 tools."""
    count = 0
    for tool_cls in _INITIAL_TOOLS:
        if tool_cls.id in registry:
            continue
        registry.register(tool_cls)
        count += 1
    count += register_filesystem_tools(registry)
    count += register_document_tools(registry)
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