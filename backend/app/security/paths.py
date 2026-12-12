"""Filesystem path validation against approved roots.

All path checks resolve symlinks and Windows junctions via :meth:`Path.resolve`
before comparison, so an entry inside an approved root that points elsewhere
is correctly rejected. Comparisons are case-insensitive on Windows.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..errors import ValidationAppError


class PathValidationError(ValidationAppError):
    code = "path_not_permitted"
    default_message = "The path is outside the approved roots."


def _case_fold(path: Path) -> str:
    if os.name == "nt":
        return str(path).lower()
    return str(path)


def is_within(child: Path, parent: Path) -> bool:
    """Return True if ``child`` resolves inside ``parent``."""
    try:
        resolved_child = Path(child).expanduser().resolve(strict=False)
        resolved_parent = Path(parent).expanduser().resolve(strict=False)
    except OSError:
        return False

    child_str = _case_fold(resolved_child)
    parent_str = _case_fold(resolved_parent)

    if child_str == parent_str:
        return True

    # Require the parent prefix to end at a directory separator so that
    # "C:/FooBar" is not considered inside "C:/Foo".
    prefix = parent_str.rstrip(os.sep) + os.sep
    return child_str.startswith(prefix)


def is_under_any(path: Path, roots: list[Path]) -> bool:
    return any(is_within(path, root) for root in roots)


def validate_under_roots(
    path: Path,
    roots: list[Path],
    *,
    must_exist: bool = False,
    must_be_file: bool = False,
    must_be_dir: bool = False,
) -> Path:
    """Validate that ``path`` is inside one of the approved ``roots``.

    Returns the resolved path on success. Raises :class:`PathValidationError`
    on failure. The error message never includes the rejected absolute path.
    """
    try:
        resolved = Path(path).expanduser().resolve(strict=False)
    except OSError as exc:
        raise PathValidationError(
            "The path could not be resolved.",
            details={"reason": type(exc).__name__},
        ) from exc

    if must_exist and not resolved.exists():
        raise PathValidationError(
            "The path does not exist.",
            details={"reason": "not_found"},
        )
    if must_be_file and not resolved.is_file():
        raise PathValidationError(
            "The path is not a file.",
            details={"reason": "not_a_file"},
        )
    if must_be_dir and not resolved.is_dir():
        raise PathValidationError(
            "The path is not a directory.",
            details={"reason": "not_a_directory"},
        )

    if not is_under_any(resolved, roots):
        raise PathValidationError(
            "The path is outside the approved roots.",
            details={"reason": "outside_roots"},
        )

    return resolved