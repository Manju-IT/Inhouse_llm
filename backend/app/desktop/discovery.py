"""Installed-application and running-process discovery.

Installed apps come from three sources:

1. **Start Menu shortcuts** — ``.lnk`` files under
   ``%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs`` (user) and
   ``%ProgramData%\\Microsoft\\Windows\\Start Menu\\Programs`` (all
   users). Targets are resolved via the Windows Script Host shell.
   Shortcuts whose target is an uninstaller are skipped.

2. **Registry Uninstall keys** — ``HKLM`` (both 64-bit and ``WOW6432Node``
   views) and ``HKCU``. Entries without ``DisplayName`` or without a
   launchable ``DisplayIcon`` are skipped.

3. **Configured aliases** — the user's
   ``PERSONALOS_DESKTOP_ALLOWED_EXECUTABLES`` list. These let a user
   launch a specific binary by an exact path that isn't in the Start
   Menu (e.g. a portable tool). They are *also* the only executables
   permitted by :meth:`Launcher.launch_executable`.

The cache is synchronous and guarded by a ``threading.Lock``. It is
refreshed on demand from :class:`DesktopManager` (which runs discovery
in a worker thread) and never automatically — the caller decides when
staleness is acceptable. The manager refreshes once at startup.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path

from ..config import Settings
from ..database.enums import DesktopAppSource
from ._win32 import (
    enum_top_level_windows,
    get_foreground_window,
    get_window_pid,
    get_window_title,
    is_available,
    is_tool_window,
    is_window_visible,
    process_name_for_pid,
)
from .contracts import InstalledApplication, RunningProcess
from .errors import DesktopNotAvailableError


logger = logging.getLogger(__name__)


_APP_ID_RE = re.compile(r"[^a-z0-9]+")
_SHORTCUT_SKIP_NAMES = {
    "uninstall", "unins", "remove", "readme", "read me",
    "documentation", "license", "licence", "whats new",
}
_START_MENU_DEFAULT_DIRS = (
    r"%APPDATA%\Microsoft\Windows\Start Menu\Programs",
    r"%ProgramData%\Microsoft\Windows\Start Menu\Programs",
)


def _normalize_app_id(display_name: str) -> str:
    lowered = (display_name or "").strip().lower()
    slug = _APP_ID_RE.sub("-", lowered).strip("-")
    return slug or "unknown"


def _expand_env(path: str) -> Path:
    expanded = os.path.expandvars(path)
    return Path(expanded)


def _shortcut_target(lnk_path: Path) -> str | None:
    """Resolve a ``.lnk`` file's target path via the WSH shell."""
    try:
        import pythoncom
        import win32com.client
    except ImportError:  # pragma: no cover - only on non-Windows
        return None
    token_initialized = False
    try:
        pythoncom.CoInitialize()
        token_initialized = True
    except Exception:
        pass
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortcut(str(lnk_path))
        target = str(getattr(shortcut, "TargetPath", "") or "")
        return target or None
    except Exception:
        return None
    finally:
        if token_initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


# --- Installed apps --------------------------------------------------


class _Collector:
    def __init__(self) -> None:
        self.by_id: dict[str, InstalledApplication] = {}
        self.by_target: dict[str, InstalledApplication] = {}
        self._id_collision_counter: dict[str, int] = {}

    def add(self, app: InstalledApplication) -> None:
        target_key = (app.launch_target or "").lower()
        if target_key and target_key in self.by_target:
            # Already discovered via a higher-priority source.
            return
        base_id = app.app_id
        candidate = base_id
        count = self._id_collision_counter.get(base_id, 0)
        while candidate in self.by_id:
            count += 1
            candidate = f"{base_id}-{count}"
        self._id_collision_counter[base_id] = count
        final = InstalledApplication(
            app_id=candidate,
            display_name=app.display_name,
            source=app.source,
            launch_target=app.launch_target,
            launch_arguments=app.launch_arguments,
            working_directory=app.working_directory,
            executable_path=app.executable_path,
            icon_path=app.icon_path,
            publisher=app.publisher,
            version=app.version,
        )
        self.by_id[candidate] = final
        if target_key:
            self.by_target[target_key] = final


def _collect_from_start_menu(collector: _Collector) -> None:
    for template in _START_MENU_DEFAULT_DIRS:
        root = _expand_env(template)
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem
            if not stem:
                continue
            if any(skip in stem.lower() for skip in _SHORTCUT_SKIP_NAMES):
                continue
            target = _shortcut_target(lnk)
            if not target:
                continue
            if any(skip in target.lower() for skip in _SHORTCUT_SKIP_NAMES):
                continue
            exe_path = target if target.lower().endswith(".exe") else None
            collector.add(
                InstalledApplication(
                    app_id=_normalize_app_id(stem),
                    display_name=stem,
                    source=DesktopAppSource.START_MENU,
                    launch_target=target,
                    executable_path=exe_path,
                    icon_path=str(lnk),
                )
            )


def _collect_from_registry(collector: _Collector) -> None:
    try:
        import winreg
    except ImportError:  # pragma: no cover - non-Windows
        return

    roots = [
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
        (
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
    ]
    for hive, key_path in roots:
        try:
            with winreg.OpenKey(hive, key_path) as root_key:
                sub_count = winreg.QueryInfoKey(root_key)[0]
                for i in range(sub_count):
                    try:
                        sub_name = winreg.EnumKey(root_key, i)
                        with winreg.OpenKey(root_key, sub_name) as sub_key:
                            _register_uninstall_entry(collector, sub_key)
                    except OSError:
                        continue
        except OSError:
            continue


def _register_uninstall_entry(collector: _Collector, key) -> None:
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return

    def _read(name: str) -> str | None:
        try:
            value, _ = winreg.QueryValueEx(key, name)
        except OSError:
            return None
        if not isinstance(value, str):
            return None
        return value.strip() or None

    display_name = _read("DisplayName")
    if not display_name:
        return
    display_icon = _read("DisplayIcon") or ""
    publisher = _read("Publisher")
    version = _read("DisplayVersion")
    install_location = _read("InstallLocation")

    # DisplayIcon may be "C:\path\app.exe" or "C:\path\app.exe,0".
    icon_path = display_icon.split(",", 1)[0].strip() if display_icon else None
    exe_path: str | None = None
    if icon_path and icon_path.lower().endswith(".exe"):
        exe_path = icon_path
    launch_target = exe_path or (install_location if install_location else None)
    if not launch_target:
        return

    collector.add(
        InstalledApplication(
            app_id=_normalize_app_id(display_name),
            display_name=display_name,
            source=DesktopAppSource.REGISTRY,
            launch_target=launch_target,
            working_directory=install_location,
            executable_path=exe_path,
            icon_path=icon_path,
            publisher=publisher,
            version=version,
        )
    )


def _collect_from_aliases(
    collector: _Collector, allowed_executables: list[str] | None
) -> None:
    if not allowed_executables:
        return
    for raw in allowed_executables:
        try:
            path = Path(raw).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not path.is_file():
            continue
        collector.add(
            InstalledApplication(
                app_id=_normalize_app_id(path.stem),
                display_name=path.stem,
                source=DesktopAppSource.ALIAS,
                launch_target=str(path),
                executable_path=str(path),
            )
        )


class DiscoveryService:
    """Discovers installed applications and running processes.

    Not thread-safe by default; the caller (``DesktopManager``) must
    serialize access. Internal cache uses a lock so that a refresh from
    one thread cannot corrupt a concurrent list call.
    """

    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._apps: list[InstalledApplication] = []
        self._by_id: dict[str, InstalledApplication] = {}
        self._last_refresh_at: float = 0.0

    # --- Availability -------------------------------------------------

    def is_available(self) -> tuple[bool, str | None]:
        if not is_available():
            return (
                False,
                "pywin32 is not installed or the platform is not Windows.",
            )
        return True, None

    # --- Installed apps -----------------------------------------------

    def refresh(self) -> int:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        collector = _Collector()
        _collect_from_start_menu(collector)
        _collect_from_registry(collector)
        _collect_from_aliases(collector, self.settings.desktop_allowed_executables)
        apps = sorted(collector.by_id.values(), key=lambda a: a.display_name.lower())
        with self._lock:
            self._apps = apps
            self._by_id = {a.app_id: a for a in apps}
            self._last_refresh_at = time.time()
        logger.info("desktop.discovery.refreshed", extra={"count": len(apps)})
        return len(apps)

    def list(self) -> list[InstalledApplication]:
        with self._lock:
            return list(self._apps)

    def search(self, query: str) -> list[InstalledApplication]:
        needle = (query or "").strip().lower()
        if not needle:
            with self._lock:
                return list(self._apps)
        with self._lock:
            return [
                a
                for a in self._apps
                if needle in a.display_name.lower()
                or needle in a.app_id.lower()
                or (a.executable_path and needle in a.executable_path.lower())
            ]

    def resolve(self, app_id: str) -> InstalledApplication | None:
        with self._lock:
            return self._by_id.get(app_id)

    def last_refresh_at(self) -> float:
        return self._last_refresh_at

    # --- Running processes -------------------------------------------

    def list_running_processes(
        self, *, max_entries: int = 500
    ) -> list[RunningProcess]:
        available, _ = self.is_available()
        if not available:
            raise DesktopNotAvailableError()
        try:
            import psutil
        except ImportError as exc:
            raise DesktopNotAvailableError(
                "psutil is not installed."
            ) from exc

        window_pids: set[int] = set()
        foreground_pid = 0
        fg_handle = get_foreground_window()
        if fg_handle:
            foreground_pid = get_window_pid(fg_handle)

        handles = enum_top_level_windows(limit=self.settings.desktop_window_search_max)
        for hwnd in handles:
            if not is_window_visible(hwnd):
                continue
            if is_tool_window(hwnd):
                continue
            if not get_window_title(hwnd):
                continue
            pid = get_window_pid(hwnd)
            if pid > 0:
                window_pids.add(pid)

        results: list[RunningProcess] = []
        try:
            for proc in psutil.process_iter(["pid", "name", "exe"]):
                if len(results) >= max_entries:
                    break
                info = proc.info
                pid = int(info.get("pid") or 0)
                if pid <= 0:
                    continue
                name = str(info.get("name") or "")
                if not name:
                    continue
                try:
                    exe = info.get("exe")
                except psutil.Error:
                    exe = None
                results.append(
                    RunningProcess(
                        pid=pid,
                        name=name,
                        executable_path=str(exe) if exe else None,
                        window_count=1 if pid in window_pids else 0,
                        is_foreground=(pid == foreground_pid),
                    )
                )
        except psutil.Error:
            pass

        # Sort: foreground first, then processes with windows, then alphabetical.
        results.sort(
            key=lambda r: (
                not r.is_foreground,
                r.window_count == 0,
                r.name.lower(),
            )
        )
        return results

    def list_running_applications(self) -> list[RunningProcess]:
        return [p for p in self.list_running_processes() if p.window_count > 0]


__all__ = ["DiscoveryService"]