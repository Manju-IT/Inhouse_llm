"""Filesystem safety helpers.

Exclusions and bounds that apply to every walker and every extractor:

- Directory names to skip (system folders, package caches, VCS dirs).
- File extensions to skip (build artefacts, temp files).
- Specific file names to skip (Windows thumbnails etc.).
- Hidden detection (dot prefix on Unix; ``FILE_ATTRIBUTE_HIDDEN`` on
  Windows).
- Size bound checks.

Nothing here invokes symlinks. ``Path.resolve(strict=True)`` is used at
the caller boundary (``app.security.paths.validate_under_roots``) to
neutralize junctions before a path is trusted.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path


# --- Default exclusions ------------------------------------------------

DEFAULT_EXCLUDED_DIRECTORY_NAMES: frozenset[str] = frozenset(
    name.lower()
    for name in (
        # Windows system
        "$Recycle.Bin",
        "System Volume Information",
        "Recovery",
        "WindowsApps",
        "Windows",
        "winsxs",
        "DriverStore",
        "Prefetch",
        # package caches / build artefacts
        "node_modules",
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".ipynb_checkpoints",
        "dist",
        "build",
        "target",
        ".next",
        ".nuxt",
        ".turbo",
        ".cache",
        "Cache",
        "Caches",
        "tmp",
        "Temp",
        # OS shell
        ".Trash",
        ".Trashes",
        "Library",  # macOS; ignored on Windows
    )
)


DEFAULT_EXCLUDED_EXTENSIONS: frozenset[str] = frozenset(
    ext.lower()
    for ext in (
        ".tmp", ".temp", ".log", ".lock", ".lck",
        ".swp", ".swo", ".bak", ".old", ".orig",
        ".pyc", ".pyo", ".pyd",
        ".class", ".o", ".obj", ".a", ".lib",
        ".dll", ".so", ".dylib", ".exe", ".sys", ".com", ".scr",
        ".msi", ".msix", ".appx", ".cab",
        ".lnk", ".url",
        ".cache",
    )
)


DEFAULT_EXCLUDED_FILENAMES: frozenset[str] = frozenset(
    name.lower()
    for name in (
        "thumbs.db",
        "desktop.ini",
        ".ds_store",
        ".gitignore",  # not indexed as content; still filesystem-visible
    )
)


def should_exclude_directory(
    name: str,
    *,
    custom_excludes: list[str] | None = None,
    include_hidden: bool = False,
) -> bool:
    """Return True if the directory should not be traversed.

    Hidden directories are excluded unless ``include_hidden`` is True.
    Dot-prefixed directories count as hidden on all platforms; on Windows
    the ``FILE_ATTRIBUTE_HIDDEN`` flag is checked separately by the caller
    when the path is available.
    """
    if not name:
        return False
    if name.startswith(".") and not include_hidden:
        return True
    lowered = name.lower()
    if lowered in DEFAULT_EXCLUDED_DIRECTORY_NAMES:
        return True
    if custom_excludes:
        custom_lower = {x.lower() for x in custom_excludes if x}
        if lowered in custom_lower:
            return True
    return False


def should_exclude_file(
    name: str,
    extension: str,
    *,
    custom_excludes: list[str] | None = None,
    include_hidden: bool = False,
) -> bool:
    if not name:
        return True
    if name.lower() in DEFAULT_EXCLUDED_FILENAMES:
        return True
    ext = extension.lower()
    if ext and ext in DEFAULT_EXCLUDED_EXTENSIONS:
        return True
    if custom_excludes:
        custom_lower = {x.lower() for x in custom_excludes if x}
        if ext in custom_lower:
            return True
    if name.startswith(".") and not include_hidden:
        return True
    return False


def is_hidden(path: Path) -> bool:
    """Return ``True`` if the path has the hidden attribute on this OS."""
    try:
        if os.name == "nt":
            attrs = os.stat(path, follow_symlinks=False).st_file_attributes
            return bool(attrs & stat.FILE_ATTRIBUTE_HIDDEN)
        return path.name.startswith(".")
    except OSError:
        return False


def max_path_length_windows() -> int:
    """Return the effective Windows path length limit (260 or extended)."""
    if os.name != "nt":
        return 4096
    try:
        import ctypes

        n = ctypes.windll.kernel32.GetLongPathAware()  # type: ignore[attr-defined]
        return 32767 if n else 260
    except Exception:  # pragma: no cover - defensive
        return 260


def to_long_path_if_needed(path: Path) -> Path:
    """Prefix with ``\\\\?\\`` on Windows for paths near the limit.

    This is only used when interacting with the OS; the logical path used
    for storage and reporting stays untouched.
    """
    if os.name != "nt":
        return path
    s = str(path)
    if s.startswith("\\\\?\\"):
        return path
    if len(s) < 240:
        return path
    if s.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + s[2:])
    return Path("\\\\?\\" + s)