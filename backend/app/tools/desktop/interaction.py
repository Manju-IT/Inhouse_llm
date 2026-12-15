"""UI Automation interaction tools."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    action_result_to_dict,
    check_uia_available,
    raise_for_desktop_error,
    require_manager,
)


class _ControlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)


class _ActionResultOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: dict


class ClickControlTool(Tool):
    id = "desktop.click_control"
    name = "Click an accessible control"
    description = (
        "Simulate a mouse click at the control's position. Requires the "
        "window to be the foreground window. Uses UIA coordinates but "
        "sends real mouse input via pywinauto — the target window is "
        "verified to be focused before the click is issued."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 25.0
    input_schema = _ControlInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ControlInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.click_control(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class InvokeControlTool(Tool):
    id = "desktop.invoke_control"
    name = "Invoke a control's default action"
    description = (
        "Invoke the control via UIA InvokePattern (equivalent to a "
        "click, but programmatic — does not require the window to be "
        "in the foreground). Fails if the control does not support the "
        "Invoke pattern."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 20.0
    input_schema = _ControlInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ControlInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.invoke_control(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class _SetTextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    text: str = Field(min_length=0, max_length=20_000)


class SetTextTool(Tool):
    id = "desktop.set_text"
    name = "Set the text of an edit control"
    description = (
        "Set an edit control's value via UIA ValuePattern. Does not fire "
        "keyboard events; use desktop.send_keys if the app requires "
        "keyboard validation (e.g. character counters). Fails if the "
        "control does not support the Value pattern."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 20.0
    input_schema = _SetTextInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _SetTextInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.set_text(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
                arguments.text,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class _ReadTextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    max_chars: int = Field(default=20_000, ge=200, le=500_000)


class _ReadTextOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    truncated: bool
    char_count: int


class ReadTextTool(Tool):
    id = "desktop.read_text"
    name = "Read the text of a control"
    description = (
        "Read the text content of a control using the best available "
        "UIA pattern (Text → Value → window_text fallback). Read-only — "
        "does not require the window to be in the foreground and does "
        "not invalidate the current observation."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 20.0
    input_schema = _ReadTextInput  # type: ignore[assignment]
    output_schema = _ReadTextOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ReadTextInput, context: ToolContext
    ) -> _ReadTextOutput:
        mgr = require_manager(context)
        try:
            text, truncated = await mgr.read_text(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
                max_chars=arguments.max_chars,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ReadTextOutput(
            text=text, truncated=truncated, char_count=len(text)
        )


class _SelectItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    item: str = Field(min_length=1, max_length=500)


class SelectItemTool(Tool):
    id = "desktop.select_item"
    name = "Select an item inside a list/combo/tree"
    description = (
        "Select an item by name within a container control (ComboBox, "
        "List, Tree). If the container supports ExpandCollapse it is "
        "expanded first and collapsed afterwards. Also works when the "
        "target control is itself a list/tree/tab item whose name "
        "matches ``item`` — in that case selection is applied directly."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 25.0
    input_schema = _SelectItemInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _SelectItemInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.select_item(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
                arguments.item,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class ExpandControlTool(Tool):
    id = "desktop.expand_control"
    name = "Expand a control (tree node, menu, combo box)"
    description = (
        "Expand a control via UIA ExpandCollapsePattern. Fails if the "
        "control does not support the pattern."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 15.0
    input_schema = _ControlInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ControlInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.expand_control(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class CollapseControlTool(Tool):
    id = "desktop.collapse_control"
    name = "Collapse a control"
    description = (
        "Collapse a control via UIA ExpandCollapsePattern. Fails if the "
        "control does not support the pattern."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 15.0
    input_schema = _ControlInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ControlInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.collapse_control(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class _ScrollControlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    direction: str = Field(default="down", max_length=16)
    amount: int = Field(default=1, ge=1, le=100)


class ScrollControlTool(Tool):
    id = "desktop.scroll_control"
    name = "Scroll a scrollable container"
    description = (
        "Scroll a scrollable container (list, pane, document) via UIA "
        "ScrollPattern. ``direction`` is up/down/left/right; ``amount`` "
        "is the number of small-increment scrolls (1..100). Fails if the "
        "control does not support the Scroll pattern."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.NONE
    timeout_seconds = 20.0
    input_schema = _ScrollControlInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ScrollControlInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.scroll_control(
                arguments.window_handle,
                arguments.observation_id,
                arguments.control_index,
                direction=arguments.direction,
                amount=arguments.amount,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class _SendKeysInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    keys: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "pywinauto key syntax: plain text plus {KEY} for named keys "
            "({ENTER}, {TAB}, {F4}, ...), ^ for Ctrl, % for Alt, + for "
            "Shift. E.g. '^a' selects all, '{TAB}' moves to the next "
            "control, '%{F4}' closes the window."
        ),
    )


class SendKeysTool(Tool):
    id = "desktop.send_keys"
    name = "Send keyboard input to a window"
    description = (
        "Send keyboard input to the window. Requires the window to be "
        "the foreground window. Uses pywinauto's key syntax: plain text "
        "plus {KEY} for named keys and ^/%/+ prefixes for Ctrl/Alt/Shift "
        "modifiers. Useful for keyboard shortcuts like Ctrl+S, Ctrl+F, "
        "Ctrl+Shift+P, or Enter after typing into a field."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 20.0
    input_schema = _SendKeysInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _SendKeysInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.send_keys(
                arguments.window_handle, arguments.keys
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))