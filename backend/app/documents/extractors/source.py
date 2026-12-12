"""Source-code extractor.

Reads the file as text, detects the language from the extension via
:func:`app.filesystem.type_detection.detect_from_path`, and splits the
text into sections. Line numbers are encoded in each section's
``location_label`` so that search results can point the user at the
right range without re-reading the file.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ...filesystem.type_detection import detect_from_path
from ..base import (
    Extractor,
    decode_bytes,
    empty_result,
    size_exceeded,
    split_text_sections,
)
from ..types import ExtractedSection, ExtractionResult, finalize_result


class SourceCodeExtractor(Extractor):
    name = "source"
    document_kinds = (DocumentKind.SOURCE_CODE,)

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
                document_kind=DocumentKind.SOURCE_CODE,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.SOURCE_CODE,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            data = path.read_bytes()
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.SOURCE_CODE,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )
        # Cap memory defensively even though size already checked.
        if len(data) > max_size_bytes:
            data = data[:max_size_bytes]
        text, _enc = decode_bytes(data)
        if not text.strip():
            return empty_result(
                document_kind=DocumentKind.SOURCE_CODE,
                status=ExtractionStatus.EMPTY,
            )

        language = detect_from_path(path).language

        # Build sections with line-number labels so search results can
        # cite "lines 42-60" instead of a generic chunk index.
        sections: list[ExtractedSection] = []
        lines = text.splitlines(keepends=True)
        buffer: list[str] = []
        buffer_len = 0
        buffer_start_line = 1
        truncated = False
        cumulative = 0

        def _flush(end_line: int) -> None:
            nonlocal buffer, buffer_len, buffer_start_line
            if not buffer:
                return
            chunk_text = "".join(buffer)
            label = (
                f"lines {buffer_start_line}-{end_line}"
                if buffer_start_line != end_line
                else f"line {buffer_start_line}"
            )
            sections.append(
                ExtractedSection(
                    text=chunk_text,
                    location_label=label,
                    char_start=cumulative - buffer_len,
                    char_end=cumulative,
                )
            )
            buffer = []
            buffer_len = 0
            buffer_start_line = end_line + 1

        for i, line in enumerate(lines, start=1):
            if cumulative >= max_chars:
                truncated = True
                break
            buffer.append(line)
            buffer_len += len(line)
            cumulative += len(line)
            if buffer_len >= max_chars:
                _flush(i)
        if buffer:
            _flush(len(lines))

        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.SOURCE_CODE.value,
                sections=sections,
                language=language,
                truncated=truncated,
            )
        )