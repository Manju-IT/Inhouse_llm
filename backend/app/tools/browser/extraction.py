"""Extraction tools: links, tables, screenshots."""

from __future__ import annotations

import base64
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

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


# --- browser.extract_links --------------------------------------------


class _LinksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class _LinkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    href: str
    element_index: int


class _LinksOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    observation_id: str
    url: str
    links: list[_LinkItem]
    total: int


class BrowserExtractLinksTool(Tool):
    id = "browser.extract_links"
    name = "Extract links from the page"
    description = (
        "Re-observe the page and return all links (anchor hrefs) as a "
        "structured list with their observation-scoped element indexes."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 30.0
    input_schema = _LinksInput  # type: ignore[assignment]
    output_schema = _LinksOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _LinksInput, context: ToolContext
    ) -> _LinksOutput:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        observation = await mgr.observe(tab_id)
        links = [
            _LinkItem(text=e.name, href=e.href or "", element_index=e.index)
            for e in observation.elements
            if e.role.value == "link" and e.href
        ]
        return _LinksOutput(
            tab_id=tab_id,
            observation_id=observation.observation_id,
            url=observation.url,
            links=links,
            total=len(links),
        )


# --- browser.extract_tables -------------------------------------------


class _TablesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class _TablesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    url: str
    tables: list[dict[str, Any]]
    total: int
    truncated: bool


class BrowserExtractTablesTool(Tool):
    id = "browser.extract_tables"
    name = "Extract HTML tables"
    description = (
        "Extract all <table> elements on the page as structured "
        "headers + rows. Bounded to 20 tables, 200 rows per table, "
        "30 cells per row, 500 chars per cell."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 30.0
    input_schema = _TablesInput  # type: ignore[assignment]
    output_schema = _TablesOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _TablesInput, context: ToolContext
    ) -> _TablesOutput:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        raw = await mgr.extract_tables(tab_id)
        page = mgr.get_page(tab_id)
        return _TablesOutput(
            tab_id=tab_id,
            url=getattr(page, "url", ""),
            tables=raw.get("tables", []),
            total=int(raw.get("total", 0) or 0),
            truncated=bool(raw.get("truncated", False)),
        )


# --- browser.screenshot ------------------------------------------------


class _ScreenshotInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    full_page: bool = False


class _ScreenshotOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    mime: str
    data_base64: str
    truncated: bool
    size_bytes: int


_MAX_SCREENSHOT_BASE64 = 4 * 1024 * 1024  # ~3MB PNG


class BrowserScreenshotTool(Tool):
    id = "browser.screenshot"
    name = "Capture a page screenshot"
    description = (
        "Capture the current page (viewport or full page) as PNG. "
        "Returns base64-encoded data. Images above ~4MB are truncated "
        "and flagged."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 20.0
    input_schema = _ScreenshotInput  # type: ignore[assignment]
    output_schema = _ScreenshotOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ScreenshotInput, context: ToolContext
    ) -> _ScreenshotOutput:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        try:
            data = await mgr.screenshot(tab_id, full_page=arguments.full_page)
        except Exception as exc:
            raise ToolPermanentError(
                f"Screenshot failed: {type(exc).__name__}: {exc}",
                code="screenshot_failed",
            ) from exc
        encoded = base64.b64encode(data).decode("ascii")
        truncated = False
        if len(encoded) > _MAX_SCREENSHOT_BASE64:
            encoded = encoded[:_MAX_SCREENSHOT_BASE64]
            truncated = True
        return _ScreenshotOutput(
            tab_id=tab_id,
            mime="image/png",
            data_base64=encoded,
            truncated=truncated,
            size_bytes=len(data),
        )