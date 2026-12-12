"""Navigation tools."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...browser.types import ActionResult
from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_browser_available,
    require_running,
    resolve_tab_id,
    session_running_state,
)


def _is_running(context: ToolContext) -> tuple[bool, str | None]:
    mgr = context.services.browser_manager
    if mgr is None:
        return False, "browser manager not initialized"
    return session_running_state(mgr)


def _raise_on_failure(result: ActionResult) -> None:
    if not result.ok:
        raise ToolPermanentError(
            result.message[:1000],
            code=result.error_code or "action_failed",
        )


# --- browser.navigate --------------------------------------------------


class _NavigateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=4000)
    tab_id: str | None = Field(default=None, max_length=64)
    wait_until: str | None = Field(default=None, max_length=32)


class BrowserNavigateTool(Tool):
    id = "browser.navigate"
    name = "Navigate to a URL"
    description = (
        "Navigate a tab to an http(s) URL. Only http and https are "
        "permitted. Other schemes (file:, javascript:, data:) are "
        "rejected. Uses the active tab if ``tab_id`` is not provided."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 45.0
    input_schema = _NavigateInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _NavigateInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        try:
            result = await mgr.navigate(
                tab_id, arguments.url, wait_until=arguments.wait_until
            )
        except ValueError as exc:
            raise ToolPermanentError(str(exc), code="invalid_url") from exc
        _raise_on_failure(result)
        return result


# --- browser.go_back ---------------------------------------------------


class _BackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class BrowserBackTool(Tool):
    id = "browser.go_back"
    name = "Go back in browser history"
    description = "Navigate the tab one entry back in history."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _BackInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _BackInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.go_back(tab_id)
        _raise_on_failure(result)
        return result


# --- browser.go_forward ------------------------------------------------


class _ForwardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class BrowserForwardTool(Tool):
    id = "browser.go_forward"
    name = "Go forward in browser history"
    description = "Navigate the tab one entry forward in history."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _ForwardInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ForwardInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.go_forward(tab_id)
        _raise_on_failure(result)
        return result


# --- browser.refresh ---------------------------------------------------


class _RefreshInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class BrowserRefreshTool(Tool):
    id = "browser.refresh"
    name = "Refresh the page"
    description = "Reload the current page."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _RefreshInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _RefreshInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.refresh(tab_id)
        _raise_on_failure(result)
        return result