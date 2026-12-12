"""Drive discovery and standard user-folder enumeration.

Windows: uses ``GetLogicalDrives`` via ctypes to enumerate mounted
drives, then ``GetVolumeInformationW`` / ``GetDiskFreeSpaceExW`` for
metadata. Non-Windows: returns the root filesystem and ``$HOME``.

User folders use the standard Windows Known Folder names via environment
variables when available, falling back to the platformdirs equivalents.
"""

from __future__ import annotations

import ctypes
import os
import string
import sys
from pathlib import Path

from .types import DriveInfo, UserFolder


_WINDOWS_REMOVABLE = 2


def _windows_drive_mask() -> int:
    try:
        return int(ctypes.windll.kernel32.GetLogicalDrives())  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover - defensive
        return 0


def _windows_volume_label(root: str) -> tuple[str | None, str | None]:
    """Return ``(label, filesystem)`` for a Windows drive root."""
    try:
        volume_name = ctypes.create_unicode_buffer(261)
        fs_name = ctypes.create_unicode_buffer(261)
        serial = ctypes.c_uint(0)
        max_len = ctypes.c_uint(0)
        flags = ctypes.c_uint(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(  # type: ignore[attr-defined]
            ctypes.c_wchar_p(root + "\\"),
            volume_name,
            len(volume_name),
            ctypes.byref(serial),
            ctypes.byref(max_len),
            ctypes.byref(flags),
            fs_name,
            len(fs_name),
        )
        if not ok:
            return None, None
        return (
            volume_name.value or None,
            fs_name.value or None,
        )
    except Exception:  # pragma: no cover - defensive
        return None, None


def _windows_drive_space(root: str) -> tuple[int | None, int | None]:
    try:
        free = ctypes.c_ulonglong(0)
        total = ctypes.c_ulonglong(0)
        total_free = ctypes.c_ulonglong(0)
        ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(  # type: ignore[attr-defined]
            ctypes.c_wchar_p(root + "\\"),
            ctypes.byref(free),
            ctypes.byref(total),
            ctypes.byref(total_free),
        )
        if not ok:
            return None, None
        return int(total.value), int(free.value)
    except Exception:  # pragma: no cover - defensive
        return None, None


def _windows_drive_type(root: str) -> int:
    try:
        return int(
            ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root + "\\"))  # type: ignore[attr-defined]
        )
    except Exception:  # pragma: no cover - defensive
        return 0


def list_drives() -> list[DriveInfo]:
    """Return all mounted drives."""
    if sys.platform != "win32":
        roots: list[str] = ["/"]
        home = Path.home()
        if str(home).startswith("/home/"):
            # Not a mount, but useful context.
            pass
        result: list[DriveInfo] = []
        for root in roots:
            try:
                usage = os.statvfs(root) if hasattr(os, "statvfs") else None
                total = usage.f_blocks * usage.f_frsize if usage else None
                free = usage.f_bavail * usage.f_frsize if usage else None
            except OSError:
                total = None
                free = None
            result.append(
                DriveInfo(
                    path=root,
                    label=None,
                    filesystem=None,
                    total_bytes=total,
                    free_bytes=free,
                    is_removable=False,
                )
            )
        return result

    mask = _windows_drive_mask()
    drives: list[DriveInfo] = []
    for letter in string.ascii_uppercase:
        bit = 1 << (ord(letter) - ord("A"))
        if not (mask & bit):
            continue
        root = f"{letter}:"
        try:
            if not Path(root + "\\").exists():
                continue
        except OSError:
            continue
        label, filesystem = _windows_volume_label(root)
        total, free = _windows_drive_space(root)
        drive_type = _windows_drive_type(root)
        drives.append(
            DriveInfo(
                path=root + "\\",
                label=label,
                filesystem=filesystem,
                total_bytes=total,
                free_bytes=free,
                is_removable=(drive_type == _WINDOWS_REMOVABLE),
            )
        )
    return drives


_USER_FOLDER_ENV_VARS: dict[str, tuple[str, ...]] = {
    "documents": ("USERPROFILE", "Documents"),
    "downloads": ("USERPROFILE", "Downloads"),
    "desktop": ("USERPROFILE", "Desktop"),
    "pictures": ("USERPROFILE", "Pictures"),
    "videos": ("USERPROFILE", "Videos"),
    "music": ("USERPROFILE", "Music"),
}


def list_user_folders() -> list[UserFolder]:
    """Return the standard user folders that exist."""
    result: list[UserFolder] = []
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    for kind, parts in _USER_FOLDER_ENV_VARS.items():
        candidate = home.joinpath(*parts[1:])
        result.append(
            UserFolder(kind=kind, path=candidate, exists=candidate.is_dir())
        )
    return result