"""Filesystem walker.

Yields :class:`DiscoveredFile` objects for one search root. Every yielded
path is guaranteed to:

- be inside a search root (resolved against symlinks and Windows
  junctions via :meth:`Path.resolve`)
- be inside ``Settings.approved_roots`` (re-verified)
- pass exclusion rules (system folders, caches, VCS, excluded
  extensions, hidden files)

Symlinks and junctions are **not** traversed by default. If
``follow_symlinks`` is enabled on a root, the walker resolves each
symlink and re-checks containment in approved roots before descending.
This closes the "junction points outside the approved roots" attack.

The walker is a sync generator so callers can consume it from a worker
thread without channel overhead. Cancellation is checked between
directory entries via :class:`WalkCancelToken`, which the indexer wires
to the ``IndexRun.cancel_requested`` flag and to task cancellation.
"""

from __future__ import annotations

import logging
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from ..config import Settings
from ..database.enums import FileKind
from ..filesystem.safety import (
    is_hidden,
    should_exclude_directory,
    should_exclude_file,
    to_long_path_if_needed,
)
from ..filesystem.type_detection import detect_from_path
from ..filesystem.types import DiscoveredFile, SearchRootSpec


logger = logging.getLogger(__name__)


class WalkCancelToken:
    """Small polling flag shared between the indexer and the walker."""

    __slots__ = ("_cancelled",)

    def __init__(self) -> None:
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled


def _within(path: Path, roots: list[Path]) -> bool:
    """Case-insensitive prefix check used purely as a defensive guard.

    The canonical version lives in :mod:`app.security.paths` and is used
    by tools. Here we inline a fast variant because the walker checks
    every file, and the canonical version allocates Path objects.
    """
    target = str(path).lower()
    for root in roots:
        root_str = str(root).lower().rstrip(os.sep) + os.sep
        if target == root_str[:-1] or target.startswith(root_str):
            return True
    return False


def walk_root(
    spec: SearchRootSpec,
    settings: Settings,
    cancel: WalkCancelToken | None = None,
    *,
    max_files: int | None = None,
) -> Iterator[DiscoveredFile]:
    """Yield :class:`DiscoveredFile` under ``spec.path``.

    ``max_files`` bounds total yielded files (``settings.search_max_filename_scan``
    in practice) so a single gigantic root cannot exhaust memory or
    runtime. The cap applies across the whole traversal, not per directory.
    """
    if not spec.enabled:
        return

    try:
        root_path = spec.path.resolve(strict=True)
    except OSError:
        logger.info("walker.root_unresolvable", extra={"path": str(spec.path)})
        return

    if not root_path.is_dir():
        logger.info("walker.root_not_directory", extra={"path": str(root_path)})
        return

    approved = settings.approved_roots
    if not _within(root_path, approved):
        logger.warning(
            "walker.root_outside_approved",
            extra={"path": str(root_path)},
        )
        return

    include_extensions = (
        {e.lower() for e in spec.include_extensions}
        if spec.include_extensions else None
    )
    exclude_directories = (
        list(spec.exclude_directories) if spec.exclude_directories else None
    )
    exclude_extensions = (
        list(spec.exclude_extensions) if spec.exclude_extensions else None
    )

    yielded = 0
    stack: list[Path] = [root_path]

    while stack:
        if cancel is not None and cancel.is_cancelled():
            return
        current_dir = stack.pop()

        try:
            directory_stat = os.stat(to_long_path_if_needed(current_dir), follow_symlinks=False)
        except OSError:
            continue

        if not stat.S_ISDIR(directory_stat.st_mode):
            continue

        try:
            entries_iter = os.scandir(to_long_path_if_needed(current_dir))
        except (PermissionError, FileNotFoundError):
            continue
        except OSError:
            continue

        with entries_iter as entries:
            for entry in entries:
                if cancel is not None and cancel.is_cancelled():
                    return
                try:
                    is_symlink = entry.is_symlink()
                    is_dir = entry.is_dir(follow_symlinks=False)
                    is_file = entry.is_file(follow_symlinks=False)
                except OSError:
                    continue

                if is_symlink and not spec.follow_symlinks:
                    continue

                name = entry.name
                entry_path = Path(entry.path)

                if is_dir:
                    if should_exclude_directory(
                        name,
                        custom_excludes=exclude_directories,
                        include_hidden=spec.include_hidden,
                    ):
                        continue
                    if not spec.include_hidden and is_hidden(entry_path):
                        continue
                    # If following symlinks, re-check containment.
                    if is_symlink and spec.follow_symlinks:
                        try:
                            resolved = entry_path.resolve(strict=True)
                        except OSError:
                            continue
                        if not _within(resolved, approved):
                            continue
                        stack.append(resolved)
                    else:
                        stack.append(entry_path)
                    continue

                if not is_file:
                    continue

                if not spec.include_hidden and (
                    name.startswith(".") or is_hidden(entry_path)
                ):
                    continue

                info = detect_from_path(name)
                ext = info.extension

                if include_extensions is not None and ext not in include_extensions:
                    continue
                if should_exclude_file(
                    name,
                    ext,
                    custom_excludes=exclude_extensions,
                    include_hidden=spec.include_hidden,
                ):
                    continue

                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                modified_at = (
                    datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                    if st.st_mtime
                    else None
                )

                yield DiscoveredFile(
                    path=entry_path.resolve(strict=False),
                    size_bytes=int(st.st_size),
                    modified_at=modified_at,
                    extension=ext,
                    file_kind=info.file_kind,
                    document_kind=info.document_kind,
                    language=info.language,
                )
                yielded += 1
                if max_files is not None and yielded >= max_files:
                    logger.info(
                        "walker.max_files_reached",
                        extra={"root": str(root_path), "limit": max_files},
                    )
                    return


def walk_file_kind_filter(
    files: Iterator[DiscoveredFile],
) -> Iterator[DiscoveredFile]:
    """Yield only files that are meaningful for indexing.

    Phase 4 indexes metadata for every file kind (so filename search
    works), but only extracts content for documents and source code.
    This filter is for callers that want the latter only.
    """
    for f in files:
        if f.file_kind in (FileKind.DOCUMENT.value, FileKind.SOURCE_CODE.value):
            yield f