"""General window-name resolution and foreground text reading."""
from __future__ import annotations

import re
import asyncio
from pathlib import PureWindowsPath
from pydantic import BaseModel, ConfigDict, Field
from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import check_desktop_available, check_uia_available, require_manager, raise_for_desktop_error
from .windows import _WindowItem, _to_window_item


def _normalize(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def resolve_windows(windows, name: str):
    """Exact process stem/title first, then unique whole-word title match."""
    target = _normalize(name)
    eligible = [w for w in windows if w.is_visible and not w.is_protected and w.handle]
    if not target:
        return []
    exact = [w for w in eligible if target in {
        _normalize(PureWindowsPath(w.process_name or "").stem),
        _normalize(w.title or ""),
    }]
    if exact:
        return exact
    return [w for w in eligible if f" {target} " in f" {_normalize(w.title or '')} "]


class NameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=150)


class SwitchOutput(BaseModel):
    window: _WindowItem
    activated: bool
    verified: bool
    message: str


class SwitchNamedWindowTool(Tool):
    id = "desktop.switch_named_window"
    name = "Switch to an existing window by application or title"
    description = "Find a unique existing visible window by process name or title and verify foreground activation. Never launches a new app. Fails with matching candidates if ambiguous."
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.NONE
    timeout_seconds = 15.0
    input_schema = NameInput
    output_schema = SwitchOutput

    @classmethod
    async def is_available(cls, context: ToolContext):
        return check_desktop_available(context)

    async def execute(self, arguments: NameInput, context: ToolContext):
        mgr = require_manager(context)
        if context.progress:
            await context.progress("desktop_window_resolve", f"Resolving a running window for {arguments.name}.")
        try:
            windows = await mgr.list_windows()
        except Exception as exc:
            raise_for_desktop_error(exc)
        matches = resolve_windows(windows, arguments.name)
        if not matches:
            raise ToolPermanentError(f"No running window matches {arguments.name!r}. List open windows or explicitly ask to launch the application.", code="window_name_unresolved")
        if len(matches) != 1:
            titles = "; ".join(f"{w.title[:100]} ({w.process_name or 'unknown'})" for w in matches[:8])
            raise ToolPermanentError(f"Several windows match {arguments.name!r}: {titles}. Specify the exact window title.", code="window_name_ambiguous")
        target = matches[0]
        active = await activate_verified(mgr, target, context)
        return SwitchOutput(window=_to_window_item(active), activated=True, verified=True, message=f"Switched to {active.title or active.process_name} and verified the foreground window.")


async def activate_verified(mgr, target, context):
    try:
        active = await mgr.get_active_window()
        if not active or (active.handle, active.process_id) != (target.handle, target.process_id):
            current = await mgr.get_window(target.handle)
            if not current or current.is_protected or not current.is_visible or current.process_id != target.process_id or current.title != target.title:
                raise ToolPermanentError("The selected window changed; retry with its current title.", code="window_not_found")
            if context.progress:
                await context.progress("desktop_activate", "Requesting foreground activation of the resolved window.")
            await mgr.activate_window(target.handle)
        active = await mgr.get_active_window()
    except ToolPermanentError:
        raise
    except Exception as exc:
        raise_for_desktop_error(exc)
    if not active or active.is_protected or (active.handle, active.process_id) != (target.handle, target.process_id):
        raise ToolPermanentError("Windows did not confirm foreground activation. Select the window manually and retry.", code="activate_failed")
    return active


# Only OS-supplied executables are allowed as special launch targets.
# Other apps are resolved from actual executable metadata / installed app ids.
_BUILTINS = {"notepad": {"notepad"}, "calculator": {"calc", "calculator", "calculatorapp"}}
_APP_STEMS = {"visual studio code": {"code"}, "google chrome": {"chrome"}, "microsoft edge": {"msedge"}}


def _process_stem(w):
    return _normalize(PureWindowsPath(w.process_name or "").stem)


def _application_candidates(windows, stems):
    return [w for w in windows if w.is_visible and not w.is_protected and w.handle and
            _process_stem(w) in stems]


def _installed_matches(apps, name):
    normalized = _normalize(name)
    exact = [a for a in apps if _normalize(a.display_name) == normalized]
    if exact:
        return exact
    return [a for a in apps if getattr(a, "executable_path", None) and
            _normalize(PureWindowsPath(a.executable_path).stem) == normalized]


def _one_window(matches, name):
    if len(matches) > 1:
        titles = "; ".join(f"{w.title[:100]} ({w.process_name or 'unknown'})" for w in matches[:8])
        raise ToolPermanentError(f"Several windows match {name!r}: {titles}. Specify an exact window title using 'switch to'.", code="window_name_ambiguous")
    return matches[0] if matches else None


class OpenWindowOutput(SwitchOutput):
    launched: bool
    reused_existing: bool


class OpenNamedWindowTool(Tool):
    id = "desktop.open_named_window"
    name = "Open or activate an application and verify its window"
    description = "Activate a unique running app by executable identity, or launch an exact discovered installed app and wait for its foreground window. Never guesses a command or launches twice."
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 60.0
    input_schema = NameInput
    output_schema = OpenWindowOutput

    @classmethod
    async def is_available(cls, context):
        return check_desktop_available(context)

    async def execute(self, arguments, context):
        mgr = require_manager(context)
        name = arguments.name.strip()
        normalized = _normalize(name)
        if not normalized:
            raise ToolPermanentError("An application name is required.", code="app_name_unresolved")
        stems = {normalized} | _APP_STEMS.get(normalized, set()) | _BUILTINS.get(normalized, set())
        launched = False
        try:
            if context.progress:
                await context.progress("desktop_window_resolve", f"Checking running windows for {name}.")
            windows = await mgr.list_windows()
            target = _one_window(_application_candidates(windows, stems), name)
            installed = None
            if target is None and normalized not in _BUILTINS:
                if context.progress:
                    await context.progress("desktop_app_discovery", f"Resolving installed application {name}.")
                apps = await mgr.list_installed_apps()
                matches = _installed_matches(apps, name)
                if not matches:
                    await mgr.refresh_discovery()
                    matches = _installed_matches(await mgr.list_installed_apps(), name)
                if len(matches) != 1:
                    raise ToolPermanentError(f"Expected one installed application named {name!r}; found {len(matches)}. List installed applications or specify the exact application name.", code="app_name_unresolved")
                installed = matches[0]
                exe = getattr(installed, "executable_path", None)
                if exe:
                    stems.add(_normalize(PureWindowsPath(exe).stem))
                windows = await mgr.list_windows()
                target = _one_window(_application_candidates(windows, stems), name)
            if target is None:
                # Launch at most once. Recheck after discovery to avoid launching
                # a duplicate if a matching window just appeared.
                windows = await mgr.list_windows()
                target = _one_window(_application_candidates(windows, stems), name)
            if target is None:
                if context.progress:
                    await context.progress("desktop_launch", f"Launching {name} once.")
                if normalized in _BUILTINS:
                    _, basename = await mgr.launch_builtin(normalized)
                else:
                    _, basename = await mgr.launch_installed(installed.app_id)
                launched = True
                if isinstance(basename, str) and basename.casefold().endswith(".exe"):
                    stems.add(_normalize(PureWindowsPath(basename).stem))
                if context.progress:
                    await context.progress("desktop_wait_window", f"Waiting for a verified {name} window.")
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 15
                while loop.time() < deadline:
                    # A Start Menu shortcut may return no PID and packaged
                    # apps may return a bootstrap PID. Match known executable
                    # stems, not a coincidental title or bootstrap PID.
                    windows = await asyncio.wait_for(mgr.list_windows(), timeout=max(.1, min(3, deadline-loop.time())))
                    target = _one_window(_application_candidates(windows, stems), name)
                    if target:
                        break
                    await asyncio.sleep(.25)
                if not target:
                    raise ToolPermanentError(f"Launch requested for {name}, but no verified window appeared. Check the application; no second launch or read was attempted.", code="desktop_window_timeout")
            active = await activate_verified(mgr, target, context)
        except ToolPermanentError:
            raise
        except asyncio.TimeoutError as exc:
            raise ToolPermanentError("Waiting for a window timed out. A launch may already have occurred; inspect open windows before retrying.", code="desktop_window_timeout") from exc
        except Exception as exc:
            raise_for_desktop_error(exc)
        message = f"{'Launched' if launched else 'Activated existing'} {active.title or active.process_name}; foreground window verified."
        return OpenWindowOutput(window=_to_window_item(active), activated=True, verified=True,
                                launched=launched, reused_existing=not launched, message=message)



class ReadWindowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_chars: int = Field(default=8000, ge=100, le=12000)
    expected_name: str | None = Field(default=None, max_length=150, description="Optional expected active application/title; fail if it does not match.")
    expected_handle: int | None = Field(default=None, gt=0, description="Verified target handle from an earlier result.")
    expected_process_id: int | None = Field(default=None, gt=0, description="Verified process ID paired with expected_handle.")


class ReadWindowOutput(BaseModel):
    window: _WindowItem
    text: str
    truncated: bool
    verified: bool
    message: str


class ReadWindowTextTool(Tool):
    id = "desktop.read_window_text"
    name = "Read accessible text in the current foreground window"
    description = "Read visible UI Automation text ranges and accessible labels of the active window. Does not capture screenshots, do OCR, or read passwords. Returns the actual text, with coverage limitations."
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 25.0
    input_schema = ReadWindowInput
    output_schema = ReadWindowOutput

    @classmethod
    async def is_available(cls, context: ToolContext):
        return check_uia_available(context)

    async def execute(self, arguments: ReadWindowInput, context: ToolContext):
        mgr = require_manager(context)
        try:
            window = await mgr.get_active_window()
            if not window or window.is_protected:
                raise ToolPermanentError("There is no readable unprotected foreground window.", code="no_readable_window")
            if (arguments.expected_handle is None) != (arguments.expected_process_id is None):
                raise ToolPermanentError("Expected window handle and process ID must be supplied together.", code="invalid_window_identity")
            if arguments.expected_handle is not None and (window.handle, window.process_id) != (arguments.expected_handle, arguments.expected_process_id):
                raise ToolPermanentError("The previously verified window is no longer active; no text was read.", code="not_foreground")
            if arguments.expected_handle is None and arguments.expected_name and not resolve_windows([window], arguments.expected_name):
                raise ToolPermanentError("The intended window is no longer active; no text was read.", code="not_foreground")
            if context.progress:
                await context.progress("desktop_read_window", "Reading accessible labels and visible text ranges.")
            text, truncated = await mgr.read_visible_window_text(window.handle, arguments.max_chars)
            active = await mgr.get_active_window()
        except ToolPermanentError:
            raise
        except Exception as exc:
            raise_for_desktop_error(exc)
        if not active or active.is_protected or (active.handle, active.process_id) != (window.handle, window.process_id):
            raise ToolPermanentError("Foreground window changed during reading. Retry with the intended window active.", code="not_foreground")
        if not text.strip():
            raise ToolPermanentError("No accessible text was exposed by this window. Screenshot OCR is not implemented by this tool.", code="no_accessible_text")
        message = f"Read {len(text)} characters of accessible text from {window.title or window.process_name}. UI Automation may omit visual-only content."
        if truncated:
            message += " Reading was bounded or incomplete."
        return ReadWindowOutput(window=_to_window_item(window), text=text, truncated=truncated, verified=True, message=message)
