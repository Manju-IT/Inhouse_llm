"""Plain-text and Markdown extractors.

Both read the file as bytes, decode with :func:`decode_bytes`, then split
the decoded string into sections of ≤ ``max_chars`` characters.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import (
    Extractor,
    decode_bytes,
    empty_result,
    size_exceeded,
    split_text_sections,
)
from ..types import ExtractionResult, finalize_result


def _read_text_capped(path: Path, max_chars: int) -> tuple[str, bool]:
    """Read up to roughly ``max_chars`` characters from ``path``.

    Reads in 64 KiB binary chunks so a misconfigured max_chars cannot
    cause the whole file to be loaded.
    """
    # 4 bytes per character worst case (UTF-32 surrogate), so read at most
    # 4 * max_chars bytes. Enough to be safe, bounded.
    max_bytes = min(4 * max_chars, 64 * 1024 * 1024)
    data = b""
    with path.open("rb") as fh:
        while len(data) < max_bytes:
            chunk = fh.read(65536)
            if not chunk:
                break
            data += chunk
    text, _enc = decode_bytes(data)
    truncated = len(text) > max_chars
    return text[:max_chars], truncated


class _BaseTextExtractor(Extractor):
    """Shared implementation for text-like formats."""

    document_kind: DocumentKind  # subclass sets

    def extract(
        self,
        path: Path,
        *,
        max_chars: int,
        max_size_bytes: int,
    ) -> ExtractionResult:
        try:
            exceeded, _size = size_exceeded(path, max_size_bytes)
        except OSError as exc:
            return empty_result(
                document_kind=self.document_kind,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=self.document_kind,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            text, truncated = _read_text_capped(path, max_chars)
        except OSError as exc:
            return empty_result(
                document_kind=self.document_kind,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )

        if not text.strip():
            return empty_result(
                document_kind=self.document_kind,
                status=ExtractionStatus.EMPTY,
            )

        sections = split_text_sections(text, max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=self.document_kind.value,
                sections=sections,
                truncated=truncated,
            )
        )


class TextExtractor(_BaseTextExtractor):
    name = "text"
    document_kinds = (DocumentKind.TXT,)
    document_kind = DocumentKind.TXT


class MarkdownExtractor(_BaseTextExtractor):
    name = "markdown"
    document_kinds = (DocumentKind.MARKDOWN,)
    document_kind = DocumentKind.MARKDOWN