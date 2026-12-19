"""On-demand, backend-owned test/helper windows. No PowerShell or shell.

Only two fixed Python modules can be launched. Startup never launches them.
A reserved title alone is insufficient to identify a diagnostic process.
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
import subprocess
import sys
import threading
from time import monotonic, sleep

import psutil

from ._win32 import is_available
from .errors import DesktopActionError

log = logging.getLogger(__name__)
BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROBE_TITLE = "PersonalOS Visual Probe"
COMPANION_TITLE = "PersonalOS Desktop Companion"
_HELPERS = {
    "probe": ("app.desktop.visual_fixture", PROBE_TITLE),
    "companion": ("app.desktop.companion", COMPANION_TITLE),
}


def is_probe_name(name: str) -> bool:
    # Exact reserved name (case/whitespace insensitive), not a substring.
    return " ".join(name.split()).casefold() == PROBE_TITLE.casefold()


def helper_availability() -> tuple[bool, str | None]:
    if not is_available():
        return False, "Native desktop helper windows require Windows and pywin32."
    try:
        if importlib.util.find_spec("tkinter") is None:
            return False, "Tkinter is not installed in the backend Python environment."
    except (ImportError, ValueError):
        return False, "Tkinter is unavailable in the backend Python environment."
    return True, None


def _module_process(pid: int, module: str, args: tuple[str, ...]) -> bool:
    try:
        proc = psutil.Process(pid)
        argv = proc.cmdline()
        # The venv redirector may replace argv[0]. Match the exact module,
        # fixed arguments, and backend working directory instead.
        return (
            len(argv) >= 3 and tuple(argv[1:]) == ("-m", module, *args)
            and Path(proc.cwd()).resolve() == BACKEND_ROOT.resolve()
            and Path(proc.exe()).name.casefold() in {"python.exe", "pythonw.exe"}
        )
    except (psutil.Error, OSError, ValueError):
        return False


class LocalHelperRuntime:
    def __init__(self):
        self._locks = {kind: threading.Lock() for kind in _HELPERS}
        self._owned: dict[str, subprocess.Popen] = {}
        self._owned_windows: dict[str, psutil.Process] = {}
        self._closing = threading.Event()

    @staticmethod
    def availability():
        return helper_availability()

    @staticmethod
    def _args(kind, port):
        if kind == "companion":
            if type(port) is not int or not 1 <= port <= 65535:
                raise DesktopActionError("Invalid local backend port.", code="helper_invalid_port")
            return ("--base-url", f"http://127.0.0.1:{port}")
        return ()

    @staticmethod
    def _descendant_pids(process):
        # Windows virtualenv's python.exe can be a redirector with a child
        # hosting the Tk window. Only consider the owned, live process tree.
        if process is None or process.poll() is not None:
            return set()
        pids = {process.pid}
        try:
            pids.update(p.pid for p in psutil.Process(process.pid).children(recursive=True))
        except psutil.Error:
            pass
        return pids

    def _find(self, kind, args, list_windows, owned=None):
        module, title = _HELPERS[kind]
        candidates = [w for w in list_windows()
                      if w.title == title and w.is_visible and w.handle and not w.is_protected]
        if len(candidates) > 1:
            raise DesktopActionError(f"Multiple {title} windows exist. Close the extra test/helper windows.", code="helper_ambiguous")
        if not candidates:
            return None
        target = candidates[0]
        if target.process_id not in self._descendant_pids(owned) and not _module_process(target.process_id, module, args):
            raise DesktopActionError(f"A window named {title} belongs to an unverified process or another backend port. Close it before starting the built-in helper.", code="helper_identity_unverified")
        return target

    def open(self, kind: str, list_windows, check, *, port: int | None = None, timeout: float = 10.0):
        """Return (unique verified WindowInfo, launched_here). Never click."""
        if kind not in _HELPERS:
            raise DesktopActionError("Unknown built-in helper.", code="helper_unknown")
        ok, reason = self.availability()
        if not ok:
            raise DesktopActionError(reason, code="helper_unavailable")
        args = self._args(kind, port)
        module, title = _HELPERS[kind]
        with self._locks[kind]:
            if self._closing.is_set():
                raise DesktopActionError("The desktop runtime is stopping.", code="helper_unavailable")
            check()
            owned = self._owned.get(kind)
            existing = self._find(kind, args, list_windows, owned)
            if existing:
                return existing, False
            launched = False
            if owned is None or owned.poll() is not None:
                check()
                if self._closing.is_set():
                    raise DesktopActionError("The desktop runtime is stopping.", code="helper_unavailable")
                # Fixed module/arguments only; no task data or arbitrary
                # executable paths reach Popen. Native GUI has no console.
                try:
                    owned = subprocess.Popen(
                        [sys.executable, "-m", module, *args],
                        cwd=str(BACKEND_ROOT), shell=False,
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except OSError as exc:
                    raise DesktopActionError(f"Could not start {title}: {type(exc).__name__}.", code="helper_launch_failed") from exc
                self._owned[kind] = owned
                launched = True
                log.info("desktop.helper.started kind=%s pid=%s", kind, owned.pid)
            until = monotonic() + timeout
            while monotonic() < until:
                check()
                if self._closing.is_set():
                    raise DesktopActionError("The desktop runtime is stopping.", code="helper_unavailable")
                target = self._find(kind, args, list_windows, owned)
                if target:
                    if target.process_id not in self._descendant_pids(owned):
                        raise DesktopActionError(f"{title} appeared from a different process during launch. No action sent.", code="helper_identity_unverified")
                    try:
                        self._owned_windows[kind] = psutil.Process(target.process_id)
                    except psutil.NoSuchProcess:
                        raise DesktopActionError(f"{title} closed during verification.", code="helper_launch_failed")
                    return target, launched
                exit_code = owned.poll()
                if exit_code is not None:
                    raise DesktopActionError(f"{title} exited before showing a window (code {exit_code}). Check Tkinter and run the backend in your logged-in Windows desktop session.", code="helper_launch_failed")
                sleep(.15)
            raise DesktopActionError(f"{title} did not show a verified window in {timeout:g}s. Inspect open windows; an existing launch is not repeated.", code="helper_window_timeout")

    def close(self):
        """Close only processes spawned by this backend, not optional manual launches."""
        self._closing.set()
        for kind in _HELPERS:
            with self._locks[kind]:
                proc = self._owned.pop(kind, None)
                child = self._owned_windows.pop(kind, None)
                # Track exact process identities, not names or arbitrary PIDs.
                owned = []
                if proc is not None and proc.poll() is None:
                    try:
                        root = psutil.Process(proc.pid)
                        owned.extend(root.children(recursive=True))
                        owned.append(root)
                    except psutil.Error:
                        pass
                if child is not None:
                    owned.append(child)
                for p in set(owned):
                    try:
                        if p.is_running():
                            p.terminate()
                    except (psutil.Error, OSError):
                        pass
                if proc is not None:
                    try:
                        if proc.poll() is None:
                            proc.terminate()
                        proc.wait(timeout=2)
                    except (OSError, subprocess.TimeoutExpired):
                        log.warning("desktop.helper.shutdown_incomplete kind=%s", kind)
