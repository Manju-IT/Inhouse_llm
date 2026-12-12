"""Phase 4 filesystem tools.

Registers the Phase 4 tool classes. Kept separate from the Phase 3
``app.tools.initial.filesystem`` module so that existing tools
(``list_directory``, ``file_metadata``, ``open_file``,
``list_roots``) are untouched.
"""

from __future__ import annotations

from ..registry import ToolRegistry
from .content_search import SearchContentTool
from .filename_search import SearchFilesTool
from .open_folder import OpenContainingFolderTool
from .recent import RecentFilesTool
from .source_search import SearchSourceCodeTool


_PHASE4_TOOLS = (
    SearchFilesTool,
    SearchContentTool,
    SearchSourceCodeTool,
    RecentFilesTool,
    OpenContainingFolderTool,
)


def register_filesystem_tools(registry: ToolRegistry) -> int:
    count = 0
    for cls in _PHASE4_TOOLS:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count


__all__ = [
    "register_filesystem_tools",
    "SearchFilesTool",
    "SearchContentTool",
    "SearchSourceCodeTool",
    "RecentFilesTool",
    "OpenContainingFolderTool",
]