"""PyAutoGUI fallback tools."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext
from ._helpers import (
    action_result_to_dict,
    check_fallback_available,
    raise_for_desktop_error,
    require_manager,
)


class _MouseClickInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    x: int = Field(ge=0, le=100_000)
    y: int = Field(ge=0, le=100_000)
    double: bool = False
    button: str = Field(default="left", max_length=8)


class _ActionResultOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: dict


class MouseClickTool(Tool):
    id = "desktop.mouse_click"
    name = "Click at a screen coordinate (fallback)"
    description = (
        "Click at (x, y) using PyAutoGUI. Requires the target window to "
        "be visible and in the foreground, and the point to be inside "
        "the window's frame. Use only when no UI Automation control "
        "exists for the target — UIA actions are preferred."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 15.0
    input_schema = _MouseClickInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_fallback_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _MouseClickInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.mouse_click(
                arguments.window_handle,
                x=arguments.x,
                y=arguments.y,
                double=arguments.double,
                button=arguments.button,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))


class _TypeTextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    text: str = Field(min_length=0, max_length=10_000)
    interval_seconds: float = Field(default=0.02, ge=0.0, le=0.5)


class TypeTextTool(Tool):
    id = "desktop.type_text"
    name = "Type text into the focused control (fallback)"
    description = (
        "Type printable text using PyAutoGUI's keyboard simulation. "
        "Requires the target window to be in the foreground. Only "
        "handles printable ASCII; use desktop.send_keys for named keys "
        "and modifiers. Use only when UIA's ValuePattern does not work "
        "on the target control."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _TypeTextInput  # type: ignore[assignment]
    output_schema = _ActionResultOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_fallback_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _TypeTextInput, context: ToolContext
    ) -> _ActionResultOutput:
        mgr = require_manager(context)
        try:
            result = await mgr.type_text(
                arguments.window_handle,
                text=arguments.text,
                interval_seconds=arguments.interval_seconds,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActionResultOutput(result=action_result_to_dict(result))