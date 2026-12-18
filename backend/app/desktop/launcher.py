"""Application and path launching.

All three methods enforce a policy:

- ``launch_installed(app_id)`` — the id must resolve via the discovery
  cache. The ``launch_target`` behind the id is never sent to the model
  or the frontend. This prevents prompt-injected URLs from being treated
  as launchable applications.

- ``launch_executable(path, args, cwd)`` — the path must appear in
  ``settings.desktop_allowed_executables`` (an explicit user-provided
  allowlist). Argument strings are split into an argv list via
  :mod:`shlex` with ``posix=False`` so Windows quoting is honored, and
  the executable is launched without ``shell=True``. No arbitrary shell
  syntax reaches cmd.exe.

- ``open_path(path)`` — delegates to ``os.startfile``, which is the
  standard "open with default handler" call on Windows. The path must
  resolve inside ``settings.approved_roots``; symlinks and junctions are
  resolved first, so a shortcut cannot escape the approved roots.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
from pathlib import Path

from ..config import Settings
from ..database.enums import DesktopAppSource
from ..errors import ValidationAppError
from ..security.paths import PathValidationError, validate_under_roots
from .discovery import DiscoveryService
from .errors import (
    DesktopActionError,
    DesktopConfigurationError,
    DesktopNotAvailableError,
)


logger = logging.getLogger(__name__)


class Launcher:
    def __init__(
        self, *, settings: Settings, discovery: DiscoveryService
    ) -> None:
        self.settings = settings
        self.discovery = discovery

    def launch_builtin(self, name: str) -> tuple[int, str]:
        """Launch only explicitly supported Windows system executables (no PATH or shell)."""
        allowed = {"notepad": "notepad.exe", "calculator": "calc.exe"}
        basename = allowed.get(name.casefold())
        if os.name != "nt" or basename is None:
            raise DesktopNotAvailableError("This built-in launch requires Windows and a supported application.")
        import win32api
        path = Path(win32api.GetSystemDirectory()) / basename
        if not path.is_file():
            raise DesktopActionError(f"Windows system application {basename} was not found.", code="app_not_found")
        try:
            from .safety import assert_action_live
            assert_action_live()
            proc = subprocess.Popen([str(path)], shell=False, close_fds=True)
        except OSError as exc:
            raise DesktopActionError(f"Could not launch {name}: {exc}", code="launch_failed") from exc
        return int(proc.pid), basename

    # --- Installed applications ---------------------------------------

    def launch_installed(self, app_id: str) -> tuple[int, str]:
        """Launch an installed application by id.

        Returns ``(pid, launch_target_redacted)``. ``pid`` is 0 when the
        target is a shortcut we handed off to ``os.startfile`` (Windows
        gives us no PID for a shell-executed shortcut). ``launch_target_redacted``
        is the exe basename or "shortcut"; the full path is never
        returned to the caller.
        """
        app = self.discovery.resolve(app_id)
        if app is None:
            raise DesktopActionError(
                f"Unknown application: {app_id}. It may not be installed, "
                f"or the app cache may be stale — refresh it from the "
                f"Computer page.",
                code="app_not_found",
            )
        target = app.launch_target
        if not target:
            raise DesktopActionError(
                f"Application {app_id} has no launch target.",
                code="no_launch_target",
            )

        basename = Path(target).name
        try:
            from .safety import assert_action_live
            assert_action_live()
            if target.lower().endswith(".lnk"):
                os.startfile(target)  # type: ignore[attr-defined]
                return 0, "shortcut"

            # Launch with Popen so we control arguments and cwd.
            argv = [target]
            if app.launch_arguments:
                try:
                    argv.extend(shlex.split(app.launch_arguments, posix=False))
                except ValueError:
                    pass
            cwd = app.working_directory if app.working_directory else None
            assert_action_live()
            proc = subprocess.Popen(  # noqa: S603 - controlled argv
                argv,
                cwd=cwd,
                shell=False,
                close_fds=True,
            )
            logger.info(
                "desktop.launcher.launched",
                extra={
                    "app_id": app_id,
                    "source": app.source.value,
                    "pid": proc.pid,
                },
            )
            return int(proc.pid), basename
        except OSError as exc:
            raise DesktopActionError(
                f"Failed to launch {app_id}: {type(exc).__name__}",
                code="launch_failed",
            ) from exc

    # --- Approved executables ----------------------------------------

    def launch_executable(
        self,
        executable_path: str,
        *,
        arguments: str | None = None,
        working_directory: str | None = None,
    ) -> tuple[int, str]:
        allowed = self.settings.desktop_allowed_executables
        if not allowed:
            raise DesktopConfigurationError(
                "No allowed executables are configured. Add the path to "
                "PERSONALOS_DESKTOP_ALLOWED_EXECUTABLES in backend/.env.",
            )
        try:
            resolved = Path(executable_path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise DesktopActionError(
                f"Executable not found: {type(exc).__name__}",
                code="exe_not_found",
            ) from exc
        if not resolved.is_file():
            raise DesktopActionError(
                "Executable path is not a file.", code="exe_not_file"
            )
        if not resolved.name.lower().endswith(".exe"):
            raise DesktopActionError(
                "Only .exe files can be launched by path.",
                code="exe_wrong_extension",
            )
        allowed_lower = {p.lower() for p in allowed}
        if str(resolved).lower() not in allowed_lower:
            raise DesktopActionError(
                "This executable is not on the allowlist.",
                code="exe_not_allowed",
            )

        argv = [str(resolved)]
        if arguments:
            try:
                argv.extend(shlex.split(arguments, posix=False))
            except ValueError as exc:
                raise DesktopActionError(
                    f"Could not parse arguments: {exc}",
                    code="argv_parse_failed",
                ) from exc

        cwd = working_directory or str(resolved.parent)
        try:
            proc = subprocess.Popen(  # noqa: S603 - allowlisted exe
                argv,
                cwd=cwd,
                shell=False,
                close_fds=True,
            )
        except OSError as exc:
            raise DesktopActionError(
                f"Failed to launch: {type(exc).__name__}",
                code="launch_failed",
            ) from exc
        logger.info(
            "desktop.launcher.launch_executable",
            extra={"exe": resolved.name, "pid": proc.pid},
        )
        return int(proc.pid), resolved.name

    # --- Paths --------------------------------------------------------

    def open_path(self, path: str) -> str:
        """Open a file or folder with the OS default handler.

        The path must be inside an approved root. Returns the resolved
        path so the caller can log it.
        """
        if not path:
            raise DesktopActionError("Path is empty.", code="empty_path")
        try:
            resolved = validate_under_roots(
                Path(path),
                self.settings.approved_roots,
                must_exist=True,
            )
        except PathValidationError as exc:
            raise DesktopActionError(
                exc.message, code=exc.code
            ) from exc
        except ValidationAppError as exc:
            raise DesktopActionError(
                str(exc), code=getattr(exc, "code", "invalid_path")
            ) from exc
        try:
            os.startfile(str(resolved))  # type: ignore[attr-defined]
        except OSError as exc:
            raise DesktopActionError(
                f"Failed to open path: {type(exc).__name__}",
                code="open_failed",
            ) from exc
        logger.info(
            "desktop.launcher.open_path",
            extra={"is_dir": resolved.is_dir()},
        )
        return str(resolved)


__all__ = ["Launcher"]