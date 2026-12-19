"""Window management tools."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_desktop_available,
    raise_for_desktop_error,
    require_manager,
)


class _WindowItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: int
    title: str
    process_id: int
    process_name: str | None
    class_name: str | None
    is_active: bool
    is_visible: bool
    state: str
    bounds: list[int] | None
    is_protected: bool


def _to_window_item(w) -> _WindowItem:
    return _WindowItem(
        handle=w.handle,
        title=w.title,
        process_id=w.process_id,
        process_name=w.process_name,
        class_name=w.class_name,
        is_active=w.is_active,
        is_visible=w.is_visible,
        state=w.state.value,
        bounds=list(w.bounds) if w.bounds else None,
        is_protected=w.is_protected,
    )


class _ListWindowsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_protected: bool = Field(
        default=True,
        description=(
            "When true (default), protected windows like UAC dialogs are "
            "included in the list with is_protected=true. They can be "
            "observed but not automated."
        ),
    )


class _ListWindowsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_WindowItem]
    total: int


class ListWindowsTool(Tool):
    id = "desktop.list_windows"
    name = "List visible windows"
    description = (
        "List all visible top-level windows. Returns handle, title, "
        "process name, class, active flag, state (normal/minimized/"
        "maximized/hidden), bounds, and whether the window is protected "
        "(UAC, Windows Security, etc.). Use the handle with the other "
        "window and observation tools."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 15.0
    input_schema = _ListWindowsInput  # type: ignore[assignment]
    output_schema = _ListWindowsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ListWindowsInput, context: ToolContext
    ) -> _ListWindowsOutput:
        mgr = require_manager(context)
        try:
            windows = await mgr.list_windows()
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        if not arguments.include_protected:
            windows = [w for w in windows if not w.is_protected]
        items = [_to_window_item(w) for w in windows]
        return _ListWindowsOutput(items=items, total=len(items))


class _NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ActiveWindowOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window: _WindowItem | None
    note: str | None


class GetActiveWindowTool(Tool):
    id = "desktop.get_active_window"
    name = "Get the active window"
    description = (
        "Return the currently focused (foreground) window with its "
        "metadata. Returns null when no user-facing window is active "
        "(e.g. the desktop is showing)."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 5.0
    input_schema = _NoInput  # type: ignore[assignment]
    output_schema = _ActiveWindowOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _NoInput, context: ToolContext
    ) -> _ActiveWindowOutput:
        mgr = require_manager(context)
        try:
            window = await mgr.get_active_window()
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        if window is None:
            return _ActiveWindowOutput(window=None, note="No active window.")
        return _ActiveWindowOutput(
            window=_to_window_item(window), note=None
        )


class _WindowHandleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)


class _ActivateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activated: bool
    window_handle: int


class ActivateWindowTool(Tool):
    id = "desktop.activate_window"
    name = "Activate (bring to front) a window"
    description = (
        "Bring the given window to the foreground. If Windows declines, wait for a verified user-assisted focus handoff. Fails if the window "
        "belongs to an elevated process that this non-elevated caller "
        "cannot activate — the user must activate it manually. Protected "
        "windows (UAC, Windows Security) are always rejected."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 80.0
    input_schema = _WindowHandleInput  # type: ignore[assignment]
    output_schema = _ActivateOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _WindowHandleInput, context: ToolContext
    ) -> _ActivateOutput:
        mgr = require_manager(context)
        try:
            await mgr.activate_window(arguments.window_handle)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ActivateOutput(
            activated=True, window_handle=arguments.window_handle
        )


class _SetStateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    state: str = Field(
        description='"minimize" | "maximize" | "restore"',
        max_length=16,
    )


class _SetStateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    window_handle: int
    state: str


class SetWindowStateTool(Tool):
    id = "desktop.set_window_state"
    name = "Minimize, maximize, or restore a window"
    description = (
        "Change the window's state: minimize, maximize, or restore (to "
        "normal). Does not activate the window — use "
        "desktop.activate_window for that."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.NONE
    timeout_seconds = 10.0
    input_schema = _SetStateInput  # type: ignore[assignment]
    output_schema = _SetStateOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _SetStateInput, context: ToolContext
    ) -> _SetStateOutput:
        mgr = require_manager(context)
        state = arguments.state.strip().lower()
        try:
            if state == "minimize":
                await mgr.minimize_window(arguments.window_handle)
            elif state == "maximize":
                await mgr.maximize_window(arguments.window_handle)
            elif state == "restore":
                await mgr.restore_window(arguments.window_handle)
            else:
                raise ToolPermanentError(
                    f"Unknown state '{state}'. Use minimize, maximize, "
                    f"or restore.",
                    code="invalid_state",
                )
        except ToolPermanentError:
            raise
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _SetStateOutput(
            ok=True, window_handle=arguments.window_handle, state=state
        )


class _CloseOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closed: bool
    window_handle: int


class CloseWindowTool(Tool):
    id = "desktop.close_window"
    name = "Close a window"
    description = (
        "Post a close message to the window. The application may prompt "
        "to save unsaved work — this tool does not force-close and does "
        "not terminate the process. Protected windows are rejected. "
        "This is a potentially destructive action and may require "
        "approval."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_DESTRUCTIVE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 10.0
    input_schema = _WindowHandleInput  # type: ignore[assignment]
    output_schema = _CloseOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _WindowHandleInput, context: ToolContext
    ) -> _CloseOutput:
        mgr = require_manager(context)
        try:
            await mgr.close_window(arguments.window_handle)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _CloseOutput(
            closed=True, window_handle=arguments.window_handle
        )