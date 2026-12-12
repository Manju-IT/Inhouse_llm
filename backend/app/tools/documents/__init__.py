"""Phase 4 document tools."""

from __future__ import annotations

from ..registry import ToolRegistry
from .compare import CompareDocumentsTool
from .reader import ReadDocumentTool
from .sections import ReadDocumentSectionsTool


_DOCUMENT_TOOLS = (
    ReadDocumentTool,
    ReadDocumentSectionsTool,
    CompareDocumentsTool,
)


def register_document_tools(registry: ToolRegistry) -> int:
    count = 0
    for cls in _DOCUMENT_TOOLS:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count


__all__ = [
    "register_document_tools",
    "ReadDocumentTool",
    "ReadDocumentSectionsTool",
    "CompareDocumentsTool",
]