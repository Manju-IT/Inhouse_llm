"""Launch tools: installed app, approved executable, path."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext
from ._helpers import (
    check_desktop_available,
    raise_for_desktop_error,
    require_manager,
)


class _LaunchAppInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "The app_id from desktop.list_installed_apps, e.g. 'vscode' "
            "or 'notepad'."
        ),
    )


class _LaunchAppOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    launched: bool
    pid: int
    target: str
    note: str


class LaunchAppTool(Tool):
    id = "desktop.launch_app"
    name = "Launch an installed application"
    description = (
        "Launch an installed application by its app_id (from "
        "desktop.list_installed_apps). The id is resolved server-side "
        "against the discovery cache; an unknown id returns an error. "
        "The full path of the launched executable is not returned — only "
        "its basename."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _LaunchAppInput  # type: ignore[assignment]
    output_schema = _LaunchAppOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _LaunchAppInput, context: ToolContext
    ) -> _LaunchAppOutput:
        mgr = require_manager(context)
        try:
            pid, target = await mgr.launch_installed(arguments.app_id)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        note = ""
        if pid == 0:
            note = (
                "Launched via a Windows shortcut; the process id is not "
                "available for shell-started shortcuts."
            )
        return _LaunchAppOutput(
            launched=True, pid=pid, target=target, note=note
        )


class _LaunchExecInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable_path: str = Field(min_length=1, max_length=2000)
    arguments: str | None = Field(default=None, max_length=2000)
    working_directory: str | None = Field(default=None, max_length=2000)


class _LaunchExecOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    launched: bool
    pid: int
    target: str


class LaunchExecutableTool(Tool):
    id = "desktop.launch_executable"
    name = "Launch an approved executable by path"
    description = (
        "Launch an executable that the user has explicitly allowlisted "
        "via PERSONALOS_DESKTOP_ALLOWED_EXECUTABLES. The path must be a "
        ".exe on the allowlist; non-.exe files and paths outside the list "
        "are rejected. ``arguments`` is parsed with Windows quoting rules "
        "and passed as an argv list (no shell execution)."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _LaunchExecInput  # type: ignore[assignment]
    output_schema = _LaunchExecOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = check_desktop_available(context)
        if not available:
            return available, reason
        if not context.settings.desktop_allowed_executables:
            return (
                False,
                "No executables are allowlisted. Add a path to "
                "PERSONALOS_DESKTOP_ALLOWED_EXECUTABLES in backend/.env.",
            )
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _LaunchExecInput, context: ToolContext
    ) -> _LaunchExecOutput:
        mgr = require_manager(context)
        try:
            pid, target = await mgr.launch_executable(
                arguments.executable_path,
                arguments=arguments.arguments,
                working_directory=arguments.working_directory,
            )
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _LaunchExecOutput(launched=True, pid=pid, target=target)


class _OpenPathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)


class _OpenPathOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opened: bool
    path: str


class OpenPathTool(Tool):
    id = "desktop.open_path"
    name = "Open a file or folder"
    description = (
        "Open a file or directory with its OS default handler. The path "
        "must resolve inside an approved filesystem root (same rules as "
        "the filesystem tools). Symlinks and junctions are resolved "
        "before the check, so a shortcut cannot escape the approved "
        "roots."
    )
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 20.0
    input_schema = _OpenPathInput  # type: ignore[assignment]
    output_schema = _OpenPathOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return check_desktop_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _OpenPathInput, context: ToolContext
    ) -> _OpenPathOutput:
        mgr = require_manager(context)
        try:
            resolved = await mgr.open_path(arguments.path)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _OpenPathOutput(opened=True, path=resolved)

class _NamedAppInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)


class LaunchNamedAppTool(LaunchAppTool):
    id = "desktop.launch_named_app"
    name = "Launch an installed application by name"
    description = "Resolve an exact discovered application name and launch it. Ambiguous or missing names are rejected; no arbitrary command execution."
    input_schema = _NamedAppInput
    timeout_seconds = 60.0

    async def execute(self, arguments: _NamedAppInput, context: ToolContext) -> _LaunchAppOutput:
        from ..base import ToolPermanentError
        mgr = require_manager(context)
        try:
            if arguments.name.strip().casefold() in {"notepad", "calculator"}:
                pid, target = await mgr.launch_builtin(arguments.name.strip())
                return _LaunchAppOutput(launched=True, pid=pid, target=arguments.name.strip(), note="Launch requested; foreground window not independently verified.")
            apps = await mgr.list_installed_apps()
            if not apps:
                await mgr.refresh_discovery()
                apps = await mgr.list_installed_apps()
            matches = {a.app_id: a for a in apps if a.display_name.strip().casefold() == arguments.name.strip().casefold()}
            if len(matches) != 1:
                raise ToolPermanentError(f"Expected one exact installed app named {arguments.name}; found {len(matches)}. List installed applications to check names.", code="app_name_unresolved")
            pid, target = await mgr.launch_installed(next(iter(matches)))
        except ToolPermanentError:
            raise
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
        return _LaunchAppOutput(launched=True, pid=pid, target=next(iter(matches.values())).display_name, note="Launch requested; foreground window not independently verified.")
