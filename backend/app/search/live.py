"""Bounded, read-only filename discovery, independent of the index."""
from __future__ import annotations

import asyncio
import os
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from ..filesystem.safety import is_hidden, should_exclude_directory, should_exclude_file
from ..filesystem.type_detection import detect_from_path
from ..security.paths import is_under_any, is_within
from .providers.base import SearchHit, filename_match_score


def scan(roots, approved, query, filters, limit, max_entries, stop, cancel=None, seconds=12):
    hits = {}
    warnings = []
    deadline = time.monotonic() + seconds
    count = 0
    q = query.strip().casefold()
    def stopped():
        return stop.is_set() or (cancel is not None and cancel.is_cancelled()) or time.monotonic() >= deadline or count >= max_entries
    def utc(value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    from collections import deque
    exact = bool(Path(q).suffix)
    first_hit_at = None
    # Each root has its own breadth-first iterator. Rotate after each entry.
    def worker(root, base):
        nonlocal count
        queue = deque([base])
        while queue and not stopped():
            directory = queue.popleft()
            try:
                if not is_within(directory, base):
                    continue
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if stopped(): return
                        count += 1
                        try:
                            p = Path(entry.path)
                            if entry.is_symlink():
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if getattr(st, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024):
                                continue
                            if not root.include_hidden and (entry.name.startswith('.') or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 2)):
                                continue
                            if stat.S_ISDIR(st.st_mode):
                                if root.recursive and not should_exclude_directory(entry.name, custom_excludes=root.exclude_directories, include_hidden=root.include_hidden):
                                    queue.append(p)
                                continue
                            if not stat.S_ISREG(st.st_mode):
                                continue
                            if exact and entry.name.casefold() != q:
                                continue
                            info = detect_from_path(p)
                            ext = info.extension
                            if should_exclude_file(entry.name, ext, custom_excludes=root.exclude_extensions, include_hidden=root.include_hidden):
                                continue
                            if root.include_extensions and ext not in {x.lower() for x in root.include_extensions}:
                                continue
                            if filters.extensions and ext not in {x.lower() for x in filters.extensions}:
                                continue
                            if not filters.matches_kind(info.file_kind, info.document_kind):
                                continue
                            score, reason = filename_match_score(q, entry.name, ext)
                            if score < 0.6:
                                continue
                            modified = datetime.fromtimestamp(st.st_mtime, timezone.utc)
                            if filters.modified_after and modified < utc(filters.modified_after):
                                continue
                            if filters.modified_before and modified > utc(filters.modified_before):
                                continue
                            if filters.min_size_bytes is not None and st.st_size < filters.min_size_bytes:
                                continue
                            if filters.max_size_bytes is not None and st.st_size > filters.max_size_bytes:
                                continue
                            resolved = p.resolve(strict=True)
                            if not is_within(resolved, base) or not is_under_any(resolved, approved):
                                continue
                            key = os.path.normcase(str(resolved))
                            hits[key] = SearchHit(str(resolved), entry.name, ext, st.st_size, modified, info.file_kind, info.document_kind, score, 'live', reason)
                            if len(hits) >= limit:
                                return
                        except (OSError, RuntimeError, ValueError):
                            if not warnings: warnings.append('Some entries could not be inspected.')
                        finally:
                            yield None
            except (OSError, RuntimeError, ValueError):
                if not warnings: warnings.append('Some directories could not be inspected.')
    active = deque()
    for root in roots:
        base = Path(root.path)
        if is_under_any(base, approved):
            active.append(worker(root, base))
    try:
        while active and not stopped() and len(hits) < limit:
            iterator = active.popleft()
            try:
                next(iterator)
            except StopIteration:
                continue
            active.append(iterator)
            # For exact filenames, give other roots a short opportunity to
            # return duplicates, then return explicitly incomplete coverage.
            if exact and hits:
                if first_hit_at is None:
                    first_hit_at = time.monotonic()
                elif time.monotonic() - first_hit_at >= 0.75:
                    break
        if active or stopped() or len(hits) >= limit:
            return list(hits.values()), False, warnings + ['Live scan budget or candidate limit reached, or cancelled.']
    finally:
        for iterator in active:
            iterator.close()
    return list(hits.values()), not warnings, warnings


async def search_live(roots, approved, query, filters, limit, max_entries, cancel=None):
    stop = threading.Event()
    try:
        return await asyncio.to_thread(scan, roots, approved, query, filters, limit, max_entries, stop, cancel)
    finally:
        stop.set()
