"""PDF extractor using PyMuPDF (import name ``fitz``).

One section per page. Pages that exceed ``max_chars`` are split at word
boundaries. Extraction stops as soon as ``max_chars`` is reached across
all pages; the remaining pages are not read. This bounds memory even for
very large PDFs.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import Extractor, empty_result, size_exceeded, split_text_sections
from ..types import ExtractedSection, ExtractionResult, finalize_result


class PdfExtractor(Extractor):
    name = "pdf"
    document_kinds = (DocumentKind.PDF,)
    requires = ("fitz",)  # PyMuPDF's import name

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
                document_kind=DocumentKind.PDF,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.PDF,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            import fitz  # type: ignore
        except ImportError:
            return empty_result(
                document_kind=DocumentKind.PDF,
                status=ExtractionStatus.UNSUPPORTED,
                error_message="PyMuPDF is not installed",
            )

        doc = None
        try:
            doc = fitz.open(str(path))
            page_count = int(doc.page_count or 0)
            sections: list[ExtractedSection] = []
            total_chars = 0
            truncated = False

            for page_index in range(page_count):
                page = doc.load_page(page_index)
                try:
                    page_text = page.get_text("text") or ""
                except Exception:
                    page_text = ""
                if not page_text.strip():
                    continue
                remaining = max_chars - total_chars
                if remaining <= 0:
                    truncated = True
                    break
                label = f"page {page_index + 1}"
                page_sections = split_text_sections(
                    page_text, remaining, location_label=label
                )
                sections.extend(page_sections)
                total_chars += sum(len(s.text) for s in page_sections)
                if total_chars >= max_chars:
                    truncated = True
                    break

            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.SUCCESS,
                    document_kind=DocumentKind.PDF.value,
                    sections=sections,
                    page_count=page_count,
                    truncated=truncated,
                )
            )
        except Exception as exc:
            return empty_result(
                document_kind=DocumentKind.PDF,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )
        finally:
            if doc is not None:
                try:
                    doc.close()
                except Exception:
                    pass