"""Wire schemas for the desktop subsystem API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import (
    DesktopAppSource,
    DesktopControlRole,
    DesktopInteractionKind,
    DesktopWindowState,
)


class InstalledAppRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str
    display_name: str
    source: DesktopAppSource
    executable_path: str | None
    icon_path: str | None
    publisher: str | None
    version: str | None


class InstalledAppList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InstalledAppRead]
    total: int


class RunningProcessRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pid: int
    name: str
    executable_path: str | None
    window_count: int
    is_foreground: bool


class RunningProcessList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RunningProcessRead]
    total: int


class WindowRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: int
    title: str
    process_id: int
    process_name: str | None
    class_name: str | None
    is_active: bool
    is_visible: bool
    state: DesktopWindowState
    bounds: tuple[int, int, int, int] | None
    is_protected: bool


class WindowList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[WindowRead]
    total: int


class ControlRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    occurrence: int = 0
    role: DesktopControlRole
    name: str
    automation_id: str
    class_name: str
    enabled: bool
    visible: bool
    bounds: tuple[int, int, int, int] | None
    supported_patterns: list[str]
    keyboard_shortcut: str | None
    checked: bool | None = None
    selected: bool | None = None


class WindowObservationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_id: str
    window_handle: int
    window_title: str
    process_name: str | None
    captured_at: datetime
    controls: list[ControlRead]
    truncated: bool
    tree_depth: int
    adapter: str | None


class ObserveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int | None = None
    max_depth: int | None = Field(default=None, ge=1, le=10)


class LaunchAppRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str = Field(min_length=1, max_length=500)


class LaunchExecutableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable_path: str = Field(min_length=1, max_length=2000)
    arguments: str | None = Field(default=None, max_length=2000)
    working_directory: str | None = Field(default=None, max_length=2000)


class OpenPathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)


class WindowHandleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)


class ClickControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)


class InvokeControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)


class SetTextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    text: str = Field(min_length=0, max_length=20_000)


class SelectItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    item: str = Field(min_length=1, max_length=500)


class ExpandControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)


class ScrollControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    observation_id: str = Field(min_length=1, max_length=32)
    control_index: int = Field(ge=0)
    direction: str = Field(default="down", max_length=16)
    amount: int = Field(default=1, ge=1, le=100)


class SendKeysRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    keys: str = Field(min_length=1, max_length=200)


class TypeTextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    text: str = Field(min_length=0, max_length=10_000)
    interval_seconds: float = Field(default=0.02, ge=0.0, le=0.5)


class MouseMoveRequest(BaseModel):
    """Move the cursor to ``(x, y)`` inside the bounds of ``window_handle``.

    ``window_handle`` is required so the backend can verify the point is
    within the target window and that the window is in the foreground
    before moving. This is the safety guard against sending input to an
    arbitrary screen location.
    """

    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    x: int = Field(ge=0, le=100_000)
    y: int = Field(ge=0, le=100_000)
    duration_seconds: float = Field(default=0.1, ge=0.0, le=2.0)


class MouseClickRequest(BaseModel):
    """Click at ``(x, y)`` inside the bounds of ``window_handle``.

    Same safety guards as :class:`MouseMoveRequest`. ``button`` is one of
    ``"left"``, ``"right"``, ``"middle"``.
    """

    model_config = ConfigDict(extra="forbid")

    window_handle: int = Field(ge=1)
    x: int = Field(ge=0, le=100_000)
    y: int = Field(ge=0, le=100_000)
    double: bool = False
    button: str = Field(default="left", max_length=8)


class ScreenshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_handle: int | None = None
    full_screen: bool = False


class ScreenshotResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mime: str
    data_base64: str
    truncated: bool
    size_bytes: int


class ClipboardWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=0, max_length=200_000)


class ClipboardReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    truncated: bool
    char_count: int


class ActionOutcomeRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    kind: DesktopInteractionKind
    message: str
    window_handle: int | None
    observation: WindowObservationRead | None
    error_code: str | None


class EmergencyStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)


class EmergencyStopStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stopped: bool
    remaining_seconds: float
    stops_at: datetime | None


class DesktopAvailability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    reason: str | None
    platform: str
    pywinauto_available: bool
    pyautogui_available: bool
    foreground_required: bool
    emergency_stop_active: bool
    protected_window_count: int
    details: dict[str, Any] = Field(default_factory=dict)