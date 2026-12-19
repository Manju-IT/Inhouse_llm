"""Screenshot, clipboard, and emergency-stop tools."""

from __future__ import annotations

import base64
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_desktop_available,
    iso,
    raise_for_desktop_error,
    require_manager,
)


# --- Screenshot ------------------------------------------------------


class _ScreenshotInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int | None = Field(
        default=None,
        ge=1,
        description=(
            "When provided, capture this unobscured foreground window. For an explicit primary-monitor capture, set full_screen=true."
        ),
    )
    full_screen: bool = False


class _ScreenshotOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mime: str
    data_base64: str
    truncated: bool
    size_bytes: int


class ScreenshotTool(Tool):
    id = "desktop.screenshot"
    name = "Capture a desktop screenshot"
    description = (
        "Capture an unobscured foreground window or explicitly selected primary monitor. Returns a complete PNG or a clear size-limit error. Use read_window_text mode=ocr for text without persisting image bytes."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 15.0
    input_schema = _ScreenshotInput  # type: ignore[assignment]
    output_schema = _ScreenshotOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = check_desktop_available(context)
        if not available:
            return available, reason
        mgr = context.services.desktop_manager
        if mgr is None:
            return False, "Desktop manager not initialized."
        ok, why = mgr.screenshot_service.is_available()
        if not ok:
            return False, why
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _ScreenshotInput, context: ToolContext
    ) -> _ScreenshotOutput:
        mgr = require_manager(context)
        if (arguments.window_handle is None) == (not arguments.full_screen):
            raise ToolPermanentError("Choose exactly one: window_handle or full_screen=true.", code="invalid_capture_scope")
        try:
            if arguments.window_handle is not None and not arguments.full_screen:
                captured = await mgr.capture_window(arguments.window_handle)
            else:
                captured = await mgr.capture_screen()
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        encoded = base64.b64encode(captured.png_bytes).decode("ascii")
        return _ScreenshotOutput(
            mime="image/png",
            data_base64=encoded,
            truncated=captured.truncated,
            size_bytes=len(captured.png_bytes),
        )


# --- Clipboard -------------------------------------------------------


class _ClipboardReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_chars: int = Field(default=5_000, ge=1, le=50_000)


class _ClipboardReadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    truncated: bool
    char_count: int


class ClipboardReadTool(Tool):
    id = "desktop.clipboard_read"
    name = "Read the clipboard"
    description = (
        "Read the current text content of the clipboard. Bounded by "
        "``max_chars`` (default 5000). Secrets matching common patterns "
        "(API keys, passwords, tokens) are redacted before the text is "
        "returned. Returns empty string when the clipboard contains "
        "non-text data."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 5.0
    input_schema = _ClipboardReadInput  # type: ignore[assignment]
    output_schema = _ClipboardReadOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = check_desktop_available(context)
        if not available:
            return available, reason
        mgr = context.services.desktop_manager
        if mgr is None:
            return False, "Desktop manager not initialized."
        ok, why = mgr.clipboard.is_available()
        if not ok:
            return False, why
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _ClipboardReadInput, context: ToolContext
    ) -> _ClipboardReadOutput:
        mgr = require_manager(context)
        try:
            text, truncated = await mgr.clipboard_read(
                max_chars=arguments.max_chars
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ClipboardReadOutput(
            text=text, truncated=truncated, char_count=len(text)
        )


class _ClipboardWriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=0, max_length=100_000)


class _ClipboardWriteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    written: bool
    char_count: int


class ClipboardWriteTool(Tool):
    id = "desktop.clipboard_write"
    name = "Write to the clipboard"
    description = (
        "Replace the clipboard contents with the given text. The "
        "previous clipboard content is not preserved by this tool — "
        "callers that need to restore it must read first and write back "
        "afterwards. Bounded to 100,000 characters."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 5.0
    input_schema = _ClipboardWriteInput  # type: ignore[assignment]
    output_schema = _ClipboardWriteOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = check_desktop_available(context)
        if not available:
            return available, reason
        mgr = context.services.desktop_manager
        if mgr is None:
            return False, "Desktop manager not initialized."
        ok, why = mgr.clipboard.is_available()
        if not ok:
            return False, why
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _ClipboardWriteInput, context: ToolContext
    ) -> _ClipboardWriteOutput:
        mgr = require_manager(context)
        try:
            await mgr.clipboard_write(arguments.text)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _ClipboardWriteOutput(
            written=True, char_count=len(arguments.text)
        )


# --- Emergency stop --------------------------------------------------


class _EmergencyStopInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_seconds: float | None = Field(
        default=None,
        gt=0.0,
        le=3600.0,
        description=(
            "Block duration in seconds. Defaults to "
            "PERSONALOS_DESKTOP_EMERGENCY_STOP_DURATION_SECONDS (30s)."
        ),
    )


class _EmergencyStopOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activated: bool
    remaining_seconds: float
    stops_at: str | None


class EmergencyStopTool(Tool):
    id = "desktop.emergency_stop"
    name = "Emergency stop for desktop actions"
    description = (
        "Immediately block all desktop actions (input synthesis, "
        "launching, window close, clipboard write) for the configured "
        "duration. Queries (list, observe, read, screenshot) remain "
        "available so the user can inspect state. Use this if the "
        "agent is producing undesirable desktop activity."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.NONE
    timeout_seconds = 5.0
    input_schema = _EmergencyStopInput  # type: ignore[assignment]
    output_schema = _EmergencyStopOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        # The emergency stop is always available when the manager exists —
        # even if UIA or fallback are unavailable, the user should be able
        # to halt whatever might still be happening.
        if context.services.desktop_manager is None:
            return False, "Desktop manager is not initialized."
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _EmergencyStopInput, context: ToolContext
    ) -> _EmergencyStopOutput:
        mgr = context.services.desktop_manager
        if mgr is None:
            from ..base import ToolPermanentError  # noqa: PLC0415

            raise ToolPermanentError(
                "Desktop manager is not initialized.", code="unavailable"
            )
        stopped, remaining, deadline = await mgr.emergency_stop_activate(
            arguments.duration_seconds
        )
        return _EmergencyStopOutput(
            activated=stopped,
            remaining_seconds=round(remaining, 2),
            stops_at=iso(deadline),
        )