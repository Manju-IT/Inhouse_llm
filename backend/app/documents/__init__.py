"""Document extraction package.

A single registry maps ``DocumentKind`` → :class:`Extractor`. Each
extractor is a class (not an instance) with:

- a human-readable name,
- the document kinds it handles,
- a tuple of optional Python module names it needs,
- an ``is_available()`` check that reports which module is missing,
- an ``extract(path, *, max_chars, max_size_bytes) -> ExtractionResult``
  method that is synchronous (the indexer dispatches it to a worker
  thread).

Missing optional libraries never raise. The registry converts them to
``ExtractionStatus.UNSUPPORTED`` so the file is still visible to filename
search and can be indexed later after the library is installed.

Phase 4 supports:
    PDF, DOCX, XLSX, PPTX, TXT, MARKDOWN, CSV, JSON, XML, HTML,
    SOURCE_CODE, ARCHIVE (metadata only).

Extractors do NOT:
    - execute macros, embedded scripts, or subprocess commands,
    - open archive members (only list them),
    - parse RTF, ODF, .xls, .doc, .ppt (unsupported; return
      ``ExtractionStatus.UNSUPPORTED``).
"""

from __future__ import annotations

from .base import Extractor, split_text_sections, decode_bytes
from .registry import ExtractorRegistry, default_registry
from .types import ArchiveEntryInfo, ExtractedSection, ExtractionResult


__all__ = [
    "ArchiveEntryInfo",
    "ExtractedSection",
    "ExtractionResult",
    "Extractor",
    "ExtractorRegistry",
    "decode_bytes",
    "default_registry",
    "split_text_sections",
]