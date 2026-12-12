"""Word (``.docx``) extractor using ``python-docx``.

Paragraphs and table cells are extracted as plain text. Headings and
other style metadata are not preserved; the indexer only needs the
textual content for keyword search.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import Extractor, empty_result, size_exceeded, split_text_sections
from ..types import ExtractionResult, finalize_result


class DocxExtractor(Extractor):
    name = "docx"
    document_kinds = (DocumentKind.DOCX,)
    requires = ("docx",)

    def extract(
        self,
        path: Path,
        *,
        max_chars: int,
        max_size_bytes: int,
    ) -> ExtractionResult:
        try:
            exceeded, _ = size_exceeded(path, max_size_bytes)
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.DOCX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.DOCX,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            from docx import Document  # type: ignore
        except ImportError:
            return empty_result(
                document_kind=DocumentKind.DOCX,
                status=ExtractionStatus.UNSUPPORTED,
                error_message="python-docx is not installed",
            )

        try:
            document = Document(str(path))
        except Exception as exc:
            return empty_result(
                document_kind=DocumentKind.DOCX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        parts: list[str] = []
        total_chars = 0
        truncated = False

        # Paragraphs.
        for paragraph in document.paragraphs:
            text = (paragraph.text or "").strip()
            if not text:
                continue
            parts.append(text)
            total_chars += len(text) + 1
            if total_chars >= max_chars:
                truncated = True
                break

        # Tables (only if room remains).
        if not truncated:
            for table in document.tables:
                for row in table.rows:
                    cells = [(cell.text or "").strip() for cell in row.cells]
                    line = " | ".join(c for c in cells if c)
                    if not line:
                        continue
                    parts.append(line)
                    total_chars += len(line) + 1
                    if total_chars >= max_chars:
                        truncated = True
                        break
                if truncated:
                    break

        combined = "\n\n".join(parts)
        if not combined.strip():
            return empty_result(
                document_kind=DocumentKind.DOCX,
                status=ExtractionStatus.EMPTY,
            )

        sections = split_text_sections(combined, max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.DOCX.value,
                sections=sections,
                truncated=truncated,
            )
        )