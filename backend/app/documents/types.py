"""Typed dataclasses for document extraction.

These are independent of SQLAlchemy and of Pydantic. They are the sole
interface between extractors and the indexer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..database.enums import ExtractionStatus


@dataclass
class ArchiveEntryInfo:
    """One entry inside an archive. No file content is read."""

    name: str
    size_bytes: int | None
    is_directory: bool


@dataclass
class ExtractedSection:
    """A contiguous span of extracted text with provenance."""

    text: str
    location_label: str | None = None
    char_start: int = 0
    char_end: int = 0


@dataclass
class ExtractionResult:
    """Result of running one :class:`Extractor` against one file."""

    status: ExtractionStatus
    document_kind: str
    sections: list[ExtractedSection] = field(default_factory=list)
    archive_entries: list[ArchiveEntryInfo] = field(default_factory=list)
    page_count: int | None = None
    sheet_count: int | None = None
    slide_count: int | None = None
    language: str | None = None
    truncated: bool = False
    total_chars: int = 0
    total_words: int = 0
    error_message: str | None = None

    @property
    def is_success(self) -> bool:
        return self.status == ExtractionStatus.SUCCESS

    @property
    def has_content(self) -> bool:
        return bool(self.sections) or bool(self.archive_entries)


def finalize_result(result: ExtractionResult) -> ExtractionResult:
    """Fill in totals and status based on section/archive content."""
    total_chars = sum(len(s.text) for s in result.sections)
    total_words = sum(len(s.text.split()) for s in result.sections)
    result.total_chars = total_chars
    result.total_words = total_words
    if result.status == ExtractionStatus.SUCCESS and not result.has_content:
        result.status = ExtractionStatus.EMPTY
    return result