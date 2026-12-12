"""Extractor ABC, shared helpers, and safe decoding."""

from __future__ import annotations

import codecs
from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from ..database.enums import DocumentKind, ExtractionStatus
from .types import (
    ExtractedSection,
    ExtractionResult,
    finalize_result,
)


# --- Base class --------------------------------------------------------


class Extractor(ABC):
    """Base class for document extractors."""

    name: ClassVar[str]
    document_kinds: ClassVar[tuple[DocumentKind, ...]] = ()
    requires: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def is_available(cls) -> tuple[bool, str | None]:
        """Return ``(available, reason_if_not)``.

        Checks that each module name in ``requires`` can be imported. No
        state is cached here; the registry caches availability at first
        use and the health endpoint re-checks on demand.
        """
        for mod in cls.requires:
            try:
                __import__(mod)
            except ImportError:
                return False, f"missing module: {mod}"
        return True, None

    def extract(
        self,
        path: Path,
        *,
        max_chars: int,
        max_size_bytes: int,
    ) -> ExtractionResult:
        """Run the format-specific extraction.

        Implementations should:

        1. Check the file size. If ``st_size > max_size_bytes`` return
           ``ExtractionResult(status=TOO_LARGE, ...)`` without opening the
           file.
        2. Extract up to ``max_chars`` characters total. Set
           ``truncated=True`` if the input was longer.
        3. Return ``ExtractionStatus.SUCCESS`` with one or more sections,
           ``EMPTY`` if the file is empty, ``UNSUPPORTED`` if the format
           is not handled, and ``ERROR`` for anything unexpected.
        4. Never raise. Wrap library exceptions and return ``ERROR`` with
           a bounded ``error_message``.
        """
        raise NotImplementedError

    # Convenience: run the format-specific path with error guards.
    def safe_extract(
        self,
        path: Path,
        *,
        max_chars: int,
        max_size_bytes: int,
    ) -> ExtractionResult:
        try:
            return self.extract(
                path, max_chars=max_chars, max_size_bytes=max_size_bytes
            )
        except Exception as exc:  # pragma: no cover - defensive
            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.ERROR,
                    document_kind=DocumentKind.UNKNOWN.value,
                    error_message=f"{type(exc).__name__}: {str(exc)[:500]}",
                )
            )


# --- Section splitting ------------------------------------------------


def split_text_sections(
    text: str,
    max_chars: int,
    *,
    location_label: str | None = None,
) -> list[ExtractedSection]:
    """Split text into sections of ≤ ``max_chars`` at word boundaries.

    ``char_start`` / ``char_end`` are offsets into the *section's own*
    text, not the original document. The indexer treats each section as
    an independent chunk; the location label provides provenance.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be > 0")
    if not text:
        return []

    text_len = len(text)
    if text_len <= max_chars:
        return [
            ExtractedSection(
                text=text,
                location_label=location_label,
                char_start=0,
                char_end=text_len,
            )
        ]

    sections: list[ExtractedSection] = []
    pos = 0
    while pos < text_len:
        end = min(pos + max_chars, text_len)
        if end < text_len:
            # Try to break on whitespace in the second half of the window.
            search_start = pos + max_chars // 2
            space = text.rfind(" ", search_start, end)
            newline = text.rfind("\n", search_start, end)
            split_at = max(space, newline)
            if split_at > pos:
                end = split_at + 1
        chunk = text[pos:end]
        sections.append(
            ExtractedSection(
                text=chunk,
                location_label=location_label,
                char_start=pos,
                char_end=end,
            )
        )
        pos = end
    return sections


# --- Encoding detection ------------------------------------------------


_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Decode bytes to text; returns ``(text, encoding_used)``.

    Order:
        1. BOM detection (UTF-8-sig, UTF-32, UTF-16).
        2. UTF-8 strict.
        3. UTF-8 with ``errors="replace"`` (always succeeds).
    """
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return data.decode(encoding, errors="replace"), encoding
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), "utf-8"


# --- File-size guard --------------------------------------------------


def size_exceeded(path: Path, max_size_bytes: int) -> tuple[bool, int]:
    """Return ``(exceeded, size)``. Raises if stat fails."""
    size = path.stat().st_size
    return size > max_size_bytes, size


def empty_result(
    *,
    document_kind: DocumentKind | str,
    status: ExtractionStatus,
    error_message: str | None = None,
) -> ExtractionResult:
    kind_value = (
        document_kind.value if isinstance(document_kind, DocumentKind)
        else str(document_kind)
    )
    return finalize_result(
        ExtractionResult(
            status=status,
            document_kind=kind_value,
            error_message=error_message,
        )
    )