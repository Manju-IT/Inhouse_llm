"""Observation tools: observe, find elements, read text."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...browser.types import (
    ElementInfo,
    ElementRole,
    PageObservation,
)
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


# --- browser.observe ---------------------------------------------------


class _ObserveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class BrowserObserveTool(Tool):
    id = "browser.observe"
    name = "Observe the current page"
    description = (
        "Capture a structured view of the current page: URL, title, "
        "visible text (bounded), and a list of interactive elements with "
        "stable observation-scoped indexes. Actions like click/fill "
        "reference elements by (observation_id, element_index); the "
        "observation must be the most recent for the tab."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 30.0
    input_schema = _ObserveInput  # type: ignore[assignment]
    output_schema = PageObservation  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ObserveInput, context: ToolContext
    ) -> PageObservation:
        mgr = require_running(context)
        if arguments.tab_id is None:
            await mgr.sync_active_tab()
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        try:
            return await mgr.observe(tab_id)
        except Exception as exc:
            raise ToolPermanentError(str(exc)[:500], code="observation_failed") from exc


# --- browser.find_elements --------------------------------------------


class _FindElementsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    role: ElementRole | None = None
    name_contains: str | None = Field(default=None, max_length=200)
    tag: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=50, ge=1, le=400)


class _FindElementsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_id: str
    tab_id: str
    matched: list[ElementInfo]
    total_matched: int


class BrowserFindElementsTool(Tool):
    id = "browser.find_elements"
    name = "Find elements matching a filter"
    description = (
        "Re-observe the page and return only the elements that match the "
        "given role, name substring, and/or tag filters. The returned "
        "``observation_id`` supersedes any previous one, so use it for "
        "subsequent actions. Each element carries its original index."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 30.0
    input_schema = _FindElementsInput  # type: ignore[assignment]
    output_schema = _FindElementsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _FindElementsInput, context: ToolContext
    ) -> _FindElementsOutput:
        mgr = require_running(context)
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        observation = await mgr.observe(tab_id)

        needle = (arguments.name_contains or "").lower()
        tag = (arguments.tag or "").lower()
        matched: list[ElementInfo] = []
        for element in observation.elements:
            if arguments.role is not None and element.role != arguments.role:
                continue
            if needle:
                haystack = " ".join(
                    (element.name, element.aria_label, element.placeholder)
                ).lower()
                if needle not in haystack:
                    continue
            if tag and element.tag.lower() != tag:
                continue
            matched.append(element)
            if len(matched) >= arguments.limit:
                break

        return _FindElementsOutput(
            observation_id=observation.observation_id,
            tab_id=tab_id,
            matched=matched,
            total_matched=len(matched),
        )


# --- browser.read_text -------------------------------------------------


class _ReadTextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)
    text_limit: int = Field(default=5000, ge=200, le=50000)


class _ReadTextOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    observation_id: str
    url: str
    title: str
    visible_text: str
    truncated: bool
    char_count: int


class BrowserReadTextTool(Tool):
    id = "browser.read_text"
    name = "Read visible page text"
    description = (
        "Re-observe the page and return only its visible text (bounded "
        "by PERSONALOS_BROWSER_MAX_OBSERVATION_TEXT_CHARS). Useful for "
        "long pages where the agent only needs the text, not the "
        "element list."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 30.0
    input_schema = _ReadTextInput  # type: ignore[assignment]
    output_schema = _ReadTextOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ReadTextInput, context: ToolContext
    ) -> _ReadTextOutput:
        mgr = require_running(context)
        if arguments.tab_id is None:
            await mgr.sync_active_tab()
        tab_id = resolve_tab_id(mgr, arguments.tab_id)
        observation = await mgr.observe(tab_id, text_limit=arguments.text_limit)
        return _ReadTextOutput(
            tab_id=tab_id,
            observation_id=observation.observation_id,
            url=observation.url,
            title=observation.title,
            visible_text=observation.visible_text,
            truncated=observation.truncated_text,
            char_count=len(observation.visible_text),
        )