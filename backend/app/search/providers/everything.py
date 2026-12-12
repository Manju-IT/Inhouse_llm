"""Everything CLI provider.

Invokes ``es.exe`` if it is available. Everything is a Windows search
tool by Voidtools; its CLI can return very large result sets very fast.

We pass a bounded ``-n`` limit and the query to ``es.exe``, then apply
Python-side filters (extension, size, date, roots) to the returned
paths. Everything's own query syntax (``dm:today``, ``size:>1mb``, etc.)
is not translated by us; users may include it in the query if they know
it, and it will be forwarded verbatim.

If ``es.exe`` is not present at the configured path and not on ``PATH``,
the provider reports ``available=False`` with a clear reason.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from ...config import Settings
from ...database.enums import DocumentKind, FileKind
from ...filesystem.type_detection import detect_from_path
from ..providers.base import (
    SearchCancelToken,
    SearchFilters,
    SearchHit,
    SearchProvider,
    filename_match_score,
    path_display,
)


logger = logging.getLogger(__name__)


class EverythingProvider(SearchProvider):
    name = "everything"

    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings
        self._es_path = self._resolve_es_path()

    def _resolve_es_path(self) -> str | None:
        if sys.platform != "win32":
            return None
        configured = self.settings.everything_es_path
        if configured:
            candidate = Path(configured).expanduser()
            if candidate.is_file():
                return str(candidate)
        on_path = shutil.which("es.exe") or shutil.which("es")
        return on_path

    def is_available(self) -> tuple[bool, str | None]:
        if sys.platform != "win32":
            return False, "Everything is only available on Windows"
        if not self._es_path:
            return (
                False,
                "es.exe not found (set PERSONALOS_EVERYTHING_ES_PATH or add it to PATH)",
            )
        return True, None

    async def search(
        self,
        *,
        query: str,
        filters: SearchFilters,
        limit: int,
        cancel: SearchCancelToken | None = None,
    ) -> AsyncIterator[SearchHit]:
        available, reason = self.is_available()
        if not available:
            logger.info("everything.unavailable", extra={"reason": reason})
            return

        # Bound the subprocess. Ask Everything for more rows than we need
        # because Python-side filtering may drop some.
        cli_limit = min(max(limit * 4, limit), self.settings.search_max_limit * 4)
        args = [
            self._es_path,  # type: ignore[list-item]
            "-n", str(cli_limit),
            "-path-column",
            "-size",
            "-date-modified",
            query,
        ]
        try:
            stdout = await self._run_es(args, timeout=10.0)
        except Exception as exc:
            logger.warning(
                "everything.invoke_failed",
                extra={"error": type(exc).__name__},
            )
            return

        emitted = 0
        for line in stdout.splitlines():
            if cancel is not None and cancel.is_cancelled():
                return
            if emitted >= limit:
                return
            stripped = line.strip()
            if not stripped:
                continue
            p = Path(stripped)
            if not p.is_file():
                continue
            if not self._passes_filters(p, filters):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            info = detect_from_path(p)
            if not filters.matches_kind(info.file_kind, info.document_kind):
                continue
            score, matched = filename_match_score(
                query, p.name, info.extension
            )
            if query.strip() and score == 0.0:
                # Everything may match on file content or metadata; keep
                # the row but with low priority.
                score = 0.1
                matched = "everything match"
            modified_at = (
                datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                if st.st_mtime else None
            )
            yield SearchHit(
                path=path_display(p),
                filename=p.name,
                extension=info.extension,
                size_bytes=int(st.st_size),
                modified_at=modified_at,
                file_kind=info.file_kind,
                document_kind=info.document_kind,
                provider_score=score,
                provider=self.name,
                match_reason=matched,
            )
            emitted += 1

    def _passes_filters(self, p: Path, filters: SearchFilters) -> bool:
        # Extensions
        if filters.extensions is not None:
            ext = p.suffix.lower()
            if ext not in {e.lower() for e in filters.extensions}:
                return False
        try:
            st = p.stat()
        except OSError:
            return False
        if filters.min_size_bytes is not None and st.st_size < filters.min_size_bytes:
            return False
        if filters.max_size_bytes is not None and st.st_size > filters.max_size_bytes:
            return False
        modified = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
        if filters.modified_after is not None and modified < filters.modified_after:
            return False
        if filters.modified_before is not None and modified > filters.modified_before:
            return False
        if filters.search_root_ids is not None:
            # Nothing to compare: root IDs map to paths the provider
            # does not know. Defer that check to the caller (service
            # post-filter). This keeps the provider independent of the DB.
            return True
        return True

    async def _run_es(self, args: list[str], *, timeout: float) -> str:
        def _run() -> str:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"es.exe returned {proc.returncode}: {proc.stderr[:200]}"
                )
            return proc.stdout

        return await asyncio.to_thread(_run)