"""HTML extractor.

Strips tags with a stdlib ``HTMLParser`` subclass that also skips the
contents of ``<script>`` and ``<style>``. Whitespace is normalized. The
resulting text is split into sections of ≤ ``max_chars`` characters.
"""

from __future__ import annotations

from html.parser import HTMLParser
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


_SKIPPED_TAGS = frozenset({"script", "style", "noscript", "template"})
_BLOCK_TAGS = frozenset(
    {
        "p", "div", "section", "article", "header", "footer", "nav",
        "aside", "main", "blockquote", "pre", "h1", "h2", "h3",
        "h4", "h5", "h6", "li", "tr", "br",
    }
)


class _TextExtractingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._depth_skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in _SKIPPED_TAGS:
            self._depth_skip += 1
            return
        if tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS and self._depth_skip > 0:
            self._depth_skip -= 1
            return
        if tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._depth_skip > 0:
            return
        stripped = data.strip()
        if not stripped:
            return
        self._parts.append(stripped)
        self._parts.append(" ")

    def text(self) -> str:
        raw = "".join(self._parts)
        # Collapse runs of blank lines and trailing spaces.
        lines = [ln.rstrip() for ln in raw.splitlines()]
        cleaned: list[str] = []
        for ln in lines:
            if ln:
                cleaned.append(ln)
        return "\n".join(cleaned)


class HtmlExtractor(Extractor):
    name = "html"
    document_kinds = (DocumentKind.HTML,)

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
                document_kind=DocumentKind.HTML,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.HTML,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            data = path.read_bytes()
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.HTML,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )
        if len(data) > max_size_bytes:
            data = data[:max_size_bytes]

        text, _enc = decode_bytes(data)
        if not text.strip():
            return empty_result(
                document_kind=DocumentKind.HTML, status=ExtractionStatus.EMPTY
            )

        parser = _TextExtractingParser()
        try:
            parser.feed(text)
            parser.close()
        except Exception as exc:
            return empty_result(
                document_kind=DocumentKind.HTML,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        cleaned = parser.text()
        if not cleaned.strip():
            return empty_result(
                document_kind=DocumentKind.HTML, status=ExtractionStatus.EMPTY
            )

        truncated = len(cleaned) > max_chars
        sections = split_text_sections(cleaned[:max_chars], max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.HTML.value,
                sections=sections,
                truncated=truncated,
            )
        )