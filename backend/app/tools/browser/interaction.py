"""Interaction tools: click, fill, type, select, press, scroll."""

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


# --- browser.click -----------------------------------------------------


class _ClickInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)


class BrowserClickTool(Tool):
    id = "browser.click"
    name = "Click an element"
    description = (
        "Click the element identified by (observation_id, element_index) "
        "from the most recent observation. Fails if the observation is "
        "stale (re-observe first)."
    )
    category = "browser"
    risk = RiskLevel.EXTERNAL_WRITE
    side_effects = SideEffectKind.EXTERNAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _ClickInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ClickInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.click(
            tab_id, arguments.observation_id, arguments.element_index
        )
        _raise_on_failure(result)
        return result


# --- browser.fill ------------------------------------------------------


class _FillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    value: str = Field(min_length=0, max_length=20_000)


class BrowserFillTool(Tool):
    id = "browser.fill"
    name = "Fill an input field"
    description = (
        "Fill the element (input, textarea, contenteditable) with the "
        "given value using Playwright's ``fill`` (which clears first). "
        "Use browser.type_text if the input requires keyboard events."
    )
    category = "browser"
    risk = RiskLevel.EXTERNAL_WRITE
    side_effects = SideEffectKind.EXTERNAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _FillInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _FillInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.fill(
            tab_id,
            arguments.observation_id,
            arguments.element_index,
            arguments.value,
        )
        _raise_on_failure(result)
        return result


# --- browser.type_text -------------------------------------------------


class _TypeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    text: str = Field(min_length=0, max_length=20_000)


class BrowserTypeTool(Tool):
    id = "browser.type_text"
    name = "Type text into an input (keyboard events)"
    description = (
        "Type text into an element using real keyboard events. Use this "
        "when a page's inputs (React, Vue, etc.) require keyboard events "
        "to update state. Slower than browser.fill."
    )
    category = "browser"
    risk = RiskLevel.EXTERNAL_WRITE
    side_effects = SideEffectKind.EXTERNAL_WRITE
    retry_safe = False
    timeout_seconds = 45.0
    input_schema = _TypeInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _TypeInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.type_text(
            tab_id,
            arguments.observation_id,
            arguments.element_index,
            arguments.text,
        )
        _raise_on_failure(result)
        return result


# --- browser.select_option --------------------------------------------


class _SelectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    value: str = Field(min_length=1, max_length=2000)


class BrowserSelectTool(Tool):
    id = "browser.select_option"
    name = "Select a dropdown option"
    description = (
        "Select an option in a <select> element by value (falling back "
        "to label if the value is not present)."
    )
    category = "browser"
    risk = RiskLevel.EXTERNAL_WRITE
    side_effects = SideEffectKind.EXTERNAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _SelectInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _SelectInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.select_option(
            tab_id,
            arguments.observation_id,
            arguments.element_index,
            arguments.value,
        )
        _raise_on_failure(result)
        return result


# --- browser.press_key ------------------------------------------------


class _PressKeyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    key: str = Field(min_length=1, max_length=64)


class BrowserPressKeyTool(Tool):
    id = "browser.press_key"
    name = "Press a key"
    description = (
        "Press a keyboard key on the page (Playwright key name: Enter, "
        "Tab, Escape, ArrowDown, ...). Useful for submitting a form "
        "after typing into an input."
    )
    category = "browser"
    risk = RiskLevel.EXTERNAL_WRITE
    side_effects = SideEffectKind.EXTERNAL_WRITE
    retry_safe = False
    timeout_seconds = 15.0
    input_schema = _PressKeyInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _PressKeyInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.press_key(tab_id, arguments.key)
        _raise_on_failure(result)
        return result


# --- browser.scroll ----------------------------------------------------


class _ScrollInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    direction: str = Field(default="down", max_length=16)
    amount_px: int = Field(default=600, ge=100, le=10_000)


class BrowserScrollTool(Tool):
    id = "browser.scroll"
    name = "Scroll the page"
    description = "Scroll the page up or down by the given pixel amount."
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 15.0
    input_schema = _ScrollInput  # type: ignore[assignment]
    output_schema = ActionResult  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ScrollInput, context: ToolContext
    ) -> ActionResult:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        result = await mgr.scroll(
            tab_id,
            direction=arguments.direction,
            amount_px=arguments.amount_px,
        )
        _raise_on_failure(result)
        return result