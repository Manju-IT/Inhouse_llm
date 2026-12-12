"""Tab management tools."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...browser.types import TabInfo
from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_browser_available,
    require_running,
    resolve_tab_id,
    session_running_state,
)


# --- browser.list_tabs -------------------------------------------------


class _ListTabsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Reserved for future filtering; currently unused.
    pass


class _ListTabsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None
    items: list[TabInfo]
    total: int
    active_tab_id: str | None


class BrowserListTabsTool(Tool):
    id = "browser.list_tabs"
    name = "List browser tabs"
    description = "List open tabs in the current browser session."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 10.0
    input_schema = _ListTabsInput  # type: ignore[assignment]
    output_schema = _ListTabsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        mgr = context.services.browser_manager
        if mgr is None:
            return False, "browser manager not initialized"
        return session_running_state(mgr)

    async def execute(  # type: ignore[override]
        self, arguments: _ListTabsInput, context: ToolContext
    ) -> _ListTabsOutput:
        mgr = require_running(context)
        tabs = mgr.list_tabs()
        return _ListTabsOutput(
            session_id=mgr.session_public_id(),
            items=tabs,
            total=len(tabs),
            active_tab_id=mgr.active_tab_id(),
        )


# --- browser.open_tab --------------------------------------------------


class _OpenTabInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, max_length=4000)


class _OpenTabOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab: TabInfo


class BrowserOpenTabTool(Tool):
    id = "browser.open_tab"
    name = "Open a new browser tab"
    description = (
        "Open a new tab in the current browser session. If ``url`` is "
        "provided, the tab navigates to it; otherwise it opens about:blank."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 40.0
    input_schema = _OpenTabInput  # type: ignore[assignment]
    output_schema = _OpenTabOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        mgr = context.services.browser_manager
        if mgr is None:
            return False, "browser manager not initialized"
        return session_running_state(mgr)

    async def execute(  # type: ignore[override]
        self, arguments: _OpenTabInput, context: ToolContext
    ) -> _OpenTabOutput:
        mgr = require_running(context)
        try:
            tab = await mgr.open_tab(arguments.url)
        except ValueError as exc:
            raise ToolPermanentError(str(exc), code="invalid_url") from exc
        except Exception as exc:
            raise ToolPermanentError(
                f"Failed to open tab: {type(exc).__name__}: {exc}",
                code="open_tab_failed",
            ) from exc
        return _OpenTabOutput(tab=tab)


# --- browser.close_tab -------------------------------------------------


class _CloseTabInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)


class _CloseTabOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closed: bool
    tab_id: str


class BrowserCloseTabTool(Tool):
    id = "browser.close_tab"
    name = "Close a browser tab"
    description = "Close the specified tab."
    category = "browser"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 15.0
    input_schema = _CloseTabInput  # type: ignore[assignment]
    output_schema = _CloseTabOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        mgr = context.services.browser_manager
        if mgr is None:
            return False, "browser manager not initialized"
        return session_running_state(mgr)

    async def execute(  # type: ignore[override]
        self, arguments: _CloseTabInput, context: ToolContext
    ) -> _CloseTabOutput:
        mgr = require_running(context)
        closed = await mgr.close_tab(arguments.tab_id)
        if not closed:
            raise ToolPermanentError(
                f"Unknown tab: {arguments.tab_id}", code="tab_not_found"
            )
        return _CloseTabOutput(closed=True, tab_id=arguments.tab_id)


# --- browser.switch_tab ------------------------------------------------


class _SwitchTabInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)


class _SwitchTabOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    active_tab_id: str | None


class BrowserSwitchTabTool(Tool):
    id = "browser.switch_tab"
    name = "Switch active tab"
    description = "Set the specified tab as the active tab."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 5.0
    input_schema = _SwitchTabInput  # type: ignore[assignment]
    output_schema = _SwitchTabOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        mgr = context.services.browser_manager
        if mgr is None:
            return False, "browser manager not initialized"
        return session_running_state(mgr)

    async def execute(  # type: ignore[override]
        self, arguments: _SwitchTabInput, context: ToolContext
    ) -> _SwitchTabOutput:
        mgr = require_running(context)
        ok = mgr.set_active_tab(arguments.tab_id)
        if not ok:
            raise ToolPermanentError(
                f"Unknown tab: {arguments.tab_id}", code="tab_not_found"
            )
        return _SwitchTabOutput(
            tab_id=arguments.tab_id, active_tab_id=mgr.active_tab_id()
        )