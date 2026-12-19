"""Shared helpers for browser tools."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..base import ToolContext, ToolPermanentError


if TYPE_CHECKING:  # pragma: no cover
    from ...browser.manager import BrowserSessionManager


async def check_browser_available(context: ToolContext) -> tuple[bool, str | None]:
    """Return ``(available, reason)`` for the browser subsystem."""
    if not context.settings.enable_browser_automation:
        return (
            False,
            "Browser automation is disabled "
            "(set PERSONALOS_ENABLE_BROWSER_AUTOMATION=true in backend/.env).",
        )
    mgr = context.services.browser_manager
    if mgr is None:
        return False, "Browser manager is not initialized."
    if mgr.is_running():
        return True, None
    return await mgr.is_available()


def require_manager(context: ToolContext) -> "BrowserSessionManager":
    if not context.settings.enable_browser_automation:
        raise ToolPermanentError(
            "Browser automation is disabled.",
            code="unavailable",
        )
    mgr = context.services.browser_manager
    if mgr is None:
        raise ToolPermanentError(
            "Browser manager is not initialized.",
            code="unavailable",
        )
    return mgr


def require_running(context: ToolContext) -> "BrowserSessionManager":
    mgr = require_manager(context)
    if not mgr.is_running():
        raise ToolPermanentError(
            "No browser session is running. Call browser.launch first.",
            code="not_running",
        )
    return mgr


def resolve_tab_id(mgr: "BrowserSessionManager", tab_id: str | None) -> str:
    if tab_id:
        return tab_id
    active = mgr.active_tab_id()
    if active is None:
        raise ToolPermanentError(
            "No active tab in the browser session.", code="no_active_tab"
        )
    return active


def session_running_state(mgr: "BrowserSessionManager") -> tuple[bool, str | None]:
    if not mgr.is_running():
        return False, "No browser session is running (call browser.launch first)."
    return True, None