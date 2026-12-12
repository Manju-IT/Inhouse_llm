"""Download interception.

Playwright fires a ``download`` event when the page triggers one. The
manager catches that event and hands the download object here.

Policy (Phase 5):

1. **Extension check** — if ``browser_allowed_download_extensions`` is
   set, a download with an extension not in that list is cancelled
   immediately with ``status="denied"`` and a clear reason.
2. **Save** — the download is saved into ``browser_downloads_dir`` with
   a prefixed filename (``<download_id>_<sanitized_name>``) so paths
   never collide.
3. **Size bound** — after saving, the file size is checked against
   ``browser_max_download_bytes``. If exceeded, the file is deleted and
   the record transitions to ``denied``.
4. **Audit** — every download is recorded in memory with its URL,
   suggested filename, saved path, actual size, and status. Records are
   bounded by an LRU-style cap so a download-heavy session cannot grow
   unbounded memory.

Users approve *opening* downloads through the standard
``filesystem.open_file`` tool (which requires ``browser_downloads_dir``
to be inside an approved root). The download itself is only a local
write; it never leaves the machine.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import Download

from ..config import Settings
from .types import DownloadRecord


logger = logging.getLogger(__name__)


_MAX_RECORDS = 200
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')
_MAX_NAME_LEN = 150


def _sanitize_filename(name: str) -> str:
    cleaned = _BAD_CHARS.sub("_", name or "").strip(". ")
    if not cleaned:
        cleaned = "download"
    if len(cleaned) > _MAX_NAME_LEN:
        head, dot, tail = cleaned.rpartition(".")
        if dot and len(tail) <= 10:
            head = head[: _MAX_NAME_LEN - len(tail) - 1]
            cleaned = f"{head}.{tail}"
        else:
            cleaned = cleaned[:_MAX_NAME_LEN]
    return cleaned


class DownloadManager:
    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings
        self._records: "OrderedDict[str, DownloadRecord]" = OrderedDict()

    # ------------------------------------------------------------------
    # Event entry point
    # ------------------------------------------------------------------

    async def handle(
        self,
        download: Download,
        *,
        session_id: str,
        tab_id: str | None,
    ) -> DownloadRecord:
        download_id = uuid.uuid4().hex[:16]
        suggested = download.suggested_filename or "download"
        safe_name = _sanitize_filename(suggested)
        url = getattr(download, "url", "") or ""
        record = DownloadRecord(
            download_id=download_id,
            tab_id=tab_id,
            url=url,
            suggested_filename=safe_name,
            saved_path=None,
            size_bytes=None,
            approved=True,  # pending decisions are enforced below
            status="pending",
            error_message=None,
            created_at=datetime.now(timezone.utc),
        )
        self._store(record)
        logger.info(
            "browser.download.intercepted",
            extra={
                "download_id": download_id,
                "tab_id": tab_id,
                "url": url[:200],
                "suggested_filename": safe_name,
            },
        )

        # --- Extension policy -------------------------------------
        allowed = self.settings.browser_allowed_download_extensions
        ext = Path(safe_name).suffix.lower()
        if allowed is not None and ext not in {e.lower() for e in allowed}:
            try:
                await download.cancel()
            except Exception:
                pass
            record.status = "denied"
            record.error_message = f"extension '{ext or '(none)'}' is not allowed"
            return record

        # --- Save --------------------------------------------------
        save_dir = self.settings.browser_downloads_dir
        try:
            save_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            try:
                await download.cancel()
            except Exception:
                pass
            record.status = "failed"
            record.error_message = f"cannot create downloads dir: {exc}"
            return record

        save_path = save_dir / f"{download_id}_{safe_name}"
        try:
            await download.save_as(str(save_path))
        except Exception as exc:
            record.status = "failed"
            record.error_message = f"save_as failed: {type(exc).__name__}: {exc}"
            return record

        # --- Size check --------------------------------------------
        try:
            size = save_path.stat().st_size
        except OSError:
            size = None

        if size is not None and size > self.settings.browser_max_download_bytes:
            try:
                save_path.unlink()
            except OSError:
                pass
            record.status = "denied"
            record.saved_path = None
            record.size_bytes = size
            record.error_message = (
                f"download of {size} bytes exceeds limit of "
                f"{self.settings.browser_max_download_bytes} bytes"
            )
            logger.info(
                "browser.download.denied_too_large",
                extra={"download_id": download_id, "size": size},
            )
            return record

        record.status = "saved"
        record.saved_path = str(save_path)
        record.size_bytes = size
        logger.info(
            "browser.download.saved",
            extra={
                "download_id": download_id,
                "path": str(save_path),
                "size": size,
            },
        )
        return record

    # ------------------------------------------------------------------
    # Query / management
    # ------------------------------------------------------------------

    def list_records(self, *, tab_id: str | None = None) -> list[DownloadRecord]:
        records = list(self._records.values())
        if tab_id is not None:
            records = [r for r in records if r.tab_id == tab_id]
        return records

    def get(self, download_id: str) -> DownloadRecord | None:
        return self._records.get(download_id)

    def clear(self) -> None:
        self._records.clear()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _store(self, record: DownloadRecord) -> None:
        self._records[record.download_id] = record
        while len(self._records) > _MAX_RECORDS:
            self._records.popitem(last=False)