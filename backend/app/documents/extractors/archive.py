"""Archive metadata extractor.

**No member content is extracted.** The extractor lists entry names,
sizes, and directory flags so that users can see what is inside an
archive without the indexer reading or writing any member.

Supported formats: ``.zip`` and all ``.tar.*`` variants that Python's
stdlib ``tarfile`` can open in read-only mode. ``.7z``, ``.rar``, ``.cab``,
and ``.iso`` are not supported (a format library would be required) and
return ``ExtractionStatus.UNSUPPORTED`` with a clear message.

Bounds:

- ``max_entries`` entries listed.
- ``max_total_bytes`` of uncompressed member sizes.
- ``max_chars`` bounds the ``sections`` (archive entries are NOT put
  into FTS5; only a single summary section is emitted).
"""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import Extractor, empty_result, size_exceeded
from ..types import (
    ArchiveEntryInfo,
    ExtractedSection,
    ExtractionResult,
    finalize_result,
)


_SUPPORTED_TAR_SUFFIXES = (
    ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2",
    ".tar.xz", ".txz",
)


class ArchiveExtractor(Extractor):
    name = "archive"
    document_kinds = (DocumentKind.ARCHIVE,)

    def extract(
        self,
        path: Path,
        *,
        max_chars: int,
        max_size_bytes: int,
        max_entries: int = 500,
        max_total_bytes: int = 200 * 1024 * 1024,
    ) -> ExtractionResult:
        try:
            exceeded, _ = size_exceeded(path, max_size_bytes)
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.ARCHIVE,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.ARCHIVE,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        name_lower = path.name.lower()
        if name_lower.endswith(".zip"):
            return self._extract_zip(path, max_entries, max_total_bytes, max_chars)
        if any(name_lower.endswith(suffix) for suffix in _SUPPORTED_TAR_SUFFIXES):
            return self._extract_tar(path, max_entries, max_total_bytes, max_chars)

        return empty_result(
            document_kind=DocumentKind.ARCHIVE,
            status=ExtractionStatus.UNSUPPORTED,
            error_message=f"unsupported archive format: {path.suffix}",
        )

    # ------------------------------------------------------------------
    # ZIP
    # ------------------------------------------------------------------

    def _extract_zip(
        self,
        path: Path,
        max_entries: int,
        max_total_bytes: int,
        max_chars: int,
    ) -> ExtractionResult:
        entries: list[ArchiveEntryInfo] = []
        total_bytes = 0
        truncated = False
        try:
            with zipfile.ZipFile(path, "r") as zf:
                for info in zf.infolist():
                    if len(entries) >= max_entries:
                        truncated = True
                        break
                    if total_bytes + (info.file_size or 0) > max_total_bytes:
                        truncated = True
                        break
                    total_bytes += info.file_size or 0
                    entries.append(
                        ArchiveEntryInfo(
                            name=info.filename,
                            size_bytes=info.file_size,
                            is_directory=info.is_dir(),
                        )
                    )
        except (zipfile.BadZipFile, OSError) as exc:
            return empty_result(
                document_kind=DocumentKind.ARCHIVE,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        return self._finalize(entries, total_bytes, truncated, max_chars)

    # ------------------------------------------------------------------
    # TAR
    # ------------------------------------------------------------------

    def _extract_tar(
        self,
        path: Path,
        max_entries: int,
        max_total_bytes: int,
        max_chars: int,
    ) -> ExtractionResult:
        entries: list[ArchiveEntryInfo] = []
        total_bytes = 0
        truncated = False
        try:
            with tarfile.open(path, "r:*") as tf:
                for info in tf:
                    if len(entries) >= max_entries:
                        truncated = True
                        break
                    size = info.size or 0
                    if total_bytes + size > max_total_bytes:
                        truncated = True
                        break
                    total_bytes += size
                    entries.append(
                        ArchiveEntryInfo(
                            name=info.name,
                            size_bytes=size,
                            is_directory=info.isdir(),
                        )
                    )
        except (tarfile.TarError, OSError) as exc:
            return empty_result(
                document_kind=DocumentKind.ARCHIVE,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        return self._finalize(entries, total_bytes, truncated, max_chars)

    # ------------------------------------------------------------------
    # Shared
    # ------------------------------------------------------------------

    def _finalize(
        self,
        entries: list[ArchiveEntryInfo],
        total_bytes: int,
        truncated: bool,
        max_chars: int,
    ) -> ExtractionResult:
        if not entries:
            return empty_result(
                document_kind=DocumentKind.ARCHIVE,
                status=ExtractionStatus.EMPTY,
            )

        # Emit a single summary section (never the raw entries) so FTS5
        # can find archives by their entry names without indexing the
        # whole listing.
        header = (
            f"Archive contains {len(entries)} entr"
            f"{'y' if len(entries) == 1 else 'ies'}, "
            f"totalling {total_bytes} uncompressed bytes.\n"
        )
        lines = [header]
        remaining = max_chars - len(header)
        for entry in entries:
            line = f"{entry.name}"
            if entry.size_bytes is not None:
                line += f"\t{entry.size_bytes}"
            line += "\n"
            if len(line) > remaining:
                break
            lines.append(line)
            remaining -= len(line)
            if remaining <= 0:
                truncated = True
                break

        summary = "".join(lines)[:max_chars]
        section = ExtractedSection(
            text=summary,
            location_label="archive index",
            char_start=0,
            char_end=len(summary),
        )
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.ARCHIVE.value,
                sections=[section],
                archive_entries=entries,
                truncated=truncated,
            )
        )