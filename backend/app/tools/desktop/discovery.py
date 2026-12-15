"""Discovery tools: installed applications, running applications."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_desktop_available,
    raise_for_desktop_error,
    require_manager,
)


class _AppItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str
    display_name: str
    source: str
    executable_path: str | None
    publisher: str | None
    version: str | None


class _ListAppsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(
        default=None,
        max_length=200,
        description="Optional case-insensitive substring filter on name or path.",
    )
    limit: int = Field(default=50, ge=1, le=500)


class _ListAppsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_AppItem]
    total: int


class ListInstalledAppsTool(Tool):
    id = "desktop.list_installed_apps"
    name = "List installed applications"
    description = (
        "List applications discovered from the Start Menu and Windows "
        "registry. Accepts an optional ``query`` to filter by name. Each "
        "item has a stable ``app_id`` that can be passed to "
        "``desktop.launch_app``. Executable paths are exposed only when "
        "the registry entry provides one."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _ListAppsInput  # type: ignore[assignment]
    output_schema = _ListAppsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ListAppsInput, context: ToolContext
    ) -> _ListAppsOutput:
        mgr = require_manager(context)
        try:
            apps = await mgr.list_installed_apps(query=arguments.query)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise  # unreachable
        # Refresh once if the cache is empty — this is the first-run case.
        if not apps and mgr.discovery.last_refresh_at() == 0.0:
            try:
                await mgr.refresh_discovery()
                apps = await mgr.list_installed_apps(query=arguments.query)
            except Exception:
                pass
        items = [
            _AppItem(
                app_id=a.app_id,
                display_name=a.display_name,
                source=a.source.value,
                executable_path=a.executable_path,
                publisher=a.publisher,
                version=a.version,
            )
            for a in apps[: arguments.limit]
        ]
        return _ListAppsOutput(items=items, total=len(apps))


class _RunningItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pid: int
    name: str
    executable_path: str | None
    window_count: int
    is_foreground: bool


class _ListRunningInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    only_with_windows: bool = Field(
        default=True,
        description=(
            "When true (default), only return processes that own at least "
            "one visible window. Set false to list background processes too."
        ),
    )
    limit: int = Field(default=50, ge=1, le=500)


class _ListRunningOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_RunningItem]
    total: int


class ListRunningAppsTool(Tool):
    id = "desktop.list_running_apps"
    name = "List running applications"
    description = (
        "List currently running applications. By default only apps with "
        "at least one visible window are returned (background services "
        "are skipped). Use this to find which applications are open "
        "before switching to one or inspecting its windows."
    )
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 15.0
    input_schema = _ListRunningInput  # type: ignore[assignment]
    output_schema = _ListRunningOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ListRunningInput, context: ToolContext
    ) -> _ListRunningOutput:
        mgr = require_manager(context)
        try:
            if arguments.only_with_windows:
                procs = await mgr.list_running_applications()
            else:
                procs = await mgr.list_running_processes()
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        items = [
            _RunningItem(
                pid=p.pid,
                name=p.name,
                executable_path=p.executable_path,
                window_count=p.window_count,
                is_foreground=p.is_foreground,
            )
            for p in procs[: arguments.limit]
        ]
        return _ListRunningOutput(items=items, total=len(procs))