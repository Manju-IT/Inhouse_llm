"""Integration tools (Phase 6).

Registers the thirteen tools that expose email, Drive, and calendar
access to the agent. Each tool begins by resolving an account via
:func:`resolve_account` so a second account can be added later without
changing the surface.

The tools are only registered when ``integrations_enabled`` is true and
at least one provider module imports successfully. Registration is
idempotent: the registry raises on duplicates, so the helper checks
membership first.
"""

from __future__ import annotations

from ..registry import ToolRegistry
from .calendar import CalendarSearchTool
from .gdrive import GdriveMetadataTool, GdriveSearchTool
from .gmail import (
    GmailListAttachmentsTool,
    GmailReadMessageTool,
    GmailReadThreadTool,
    GmailRetrieveAttachmentTool,
    GmailSearchTool,
)
from .open_original import OpenOriginalTool
from .outlook import (
    OutlookListAttachmentsTool,
    OutlookReadMessageTool,
    OutlookRetrieveAttachmentTool,
    OutlookSearchTool,
)


_INTEGRATION_TOOLS = (
    GmailSearchTool,
    GmailReadMessageTool,
    GmailReadThreadTool,
    GmailListAttachmentsTool,
    GmailRetrieveAttachmentTool,
    OutlookSearchTool,
    OutlookReadMessageTool,
    OutlookListAttachmentsTool,
    OutlookRetrieveAttachmentTool,
    GdriveSearchTool,
    GdriveMetadataTool,
    CalendarSearchTool,
    OpenOriginalTool,
)


def register_integration_tools(registry: ToolRegistry) -> int:
    count = 0
    for cls in _INTEGRATION_TOOLS:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count


__all__ = [
    "register_integration_tools",
    "GmailSearchTool",
    "GmailReadMessageTool",
    "GmailReadThreadTool",
    "GmailListAttachmentsTool",
    "GmailRetrieveAttachmentTool",
    "OutlookSearchTool",
    "OutlookReadMessageTool",
    "OutlookListAttachmentsTool",
    "OutlookRetrieveAttachmentTool",
    "GdriveSearchTool",
    "GdriveMetadataTool",
    "CalendarSearchTool",
    "OpenOriginalTool",
]