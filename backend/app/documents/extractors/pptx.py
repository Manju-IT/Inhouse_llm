"""PowerPoint (``.pptx``) extractor using ``python-pptx``.

One section per slide. Only text frames are read; embedded images and
charts are ignored.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import Extractor, empty_result, size_exceeded, split_text_sections
from ..types import ExtractedSection, ExtractionResult, finalize_result


class PptxExtractor(Extractor):
    name = "pptx"
    document_kinds = (DocumentKind.PPTX,)
    requires = ("pptx",)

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
                document_kind=DocumentKind.PPTX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.PPTX,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            from pptx import Presentation  # type: ignore
        except ImportError:
            return empty_result(
                document_kind=DocumentKind.PPTX,
                status=ExtractionStatus.UNSUPPORTED,
                error_message="python-pptx is not installed",
            )

        try:
            presentation = Presentation(str(path))
        except Exception as exc:
            return empty_result(
                document_kind=DocumentKind.PPTX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        try:
            sections: list[ExtractedSection] = []
            total_chars = 0
            truncated = False
            slide_count = 0

            for index, slide in enumerate(presentation.slides):
                slide_count = index + 1
                slide_texts: list[str] = []
                for shape in slide.shapes:
                    text = getattr(shape, "text", None)
                    if text and text.strip():
                        slide_texts.append(text.strip())
                if not slide_texts:
                    continue
                combined = "\n\n".join(slide_texts)
                remaining = max_chars - total_chars
                if remaining <= 0:
                    truncated = True
                    break
                slide_sections = split_text_sections(
                    combined, remaining, location_label=f"slide {index + 1}"
                )
                sections.extend(slide_sections)
                total_chars += sum(len(s.text) for s in slide_sections)
                if total_chars >= max_chars:
                    truncated = True
                    break

            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.SUCCESS,
                    document_kind=DocumentKind.PPTX.value,
                    sections=sections,
                    slide_count=slide_count,
                    truncated=truncated,
                )
            )
        finally:
            try:
                presentation  # noqa: B018
            except Exception:
                pass