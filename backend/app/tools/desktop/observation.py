"""Observation tools: observe a window, find controls."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import DesktopControlRole, RiskLevel
from ..base import SideEffectKind, Tool, ToolContext
from ._helpers import (
    check_uia_available,
    observation_to_dict,
    raise_for_desktop_error,
    require_manager,
)


class _ObserveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    max_depth: int | None = Field(default=None, ge=1, le=10)


class _ObserveOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation: dict[str, Any]


class ObserveWindowTool(Tool):
    id = "desktop.observe_window"
    name = "Observe a window's accessible controls"
    description = (
        "Capture a structured view of the window's UI Automation tree. "
        "Returns an ``observation_id`` and a list of interactive "
        "controls (buttons, edits, list items, etc.) with role, name, "
        "automation id, enabled state, bounds, and the supported UIA "
        "patterns. Actions reference controls by "
        "(observation_id, control.index); the observation must be the "
        "most recent for the window or it will be rejected as stale."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 45.0
    input_schema = _ObserveInput  # type: ignore[assignment]
    output_schema = _ObserveOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ObserveInput, context: ToolContext
    ) -> _ObserveOutput:
        mgr = require_manager(context)
        try:
            obs = await mgr.observe_window(
                arguments.window_handle, max_depth=arguments.max_depth
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ObserveOutput(observation=observation_to_dict(obs))


class _FindControlsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    role: DesktopControlRole | None = Field(
        default=None,
        description=(
            "Optional role filter (button, edit, combobox, checkbox, "
            "radio, menuitem, tabitem, treeitem, listitem, text, ...)."
        ),
    )
    name_contains: str | None = Field(default=None, max_length=200)
    automation_id: str | None = Field(default=None, max_length=200)
    enabled_only: bool | None = Field(default=None)
    limit: int = Field(default=50, ge=1, le=500)


class _FindControlsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_id: str
    window_handle: int
    matched: list[dict[str, Any]]
    total_matched: int


class FindControlsTool(Tool):
    id = "desktop.find_controls"
    name = "Find accessible controls matching a filter"
    description = (
        "Re-observe the window and return only the controls matching the "
        "given filter (role, name substring, automation id, enabled "
        "state). The returned ``observation_id`` supersedes any previous "
        "one for the window — use it for subsequent actions. Each "
        "control carries its original index in the full observation."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 45.0
    input_schema = _FindControlsInput  # type: ignore[assignment]
    output_schema = _FindControlsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_uia_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _FindControlsInput, context: ToolContext
    ) -> _FindControlsOutput:
        mgr = require_manager(context)
        try:
            observation_id, matched = await mgr.find_controls(
                arguments.window_handle,
                role=arguments.role,
                name_contains=arguments.name_contains,
                automation_id=arguments.automation_id,
                enabled_only=arguments.enabled_only,
                limit=arguments.limit,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        from ._helpers import control_to_dict  # noqa: PLC0415

        return _FindControlsOutput(
            observation_id=observation_id,
            window_handle=arguments.window_handle,
            matched=[control_to_dict(c) for c in matched],
            total_matched=len(matched),
        )