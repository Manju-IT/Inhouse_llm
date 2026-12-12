"""Extractor registry.

The registry stores extractor **classes**, keyed both by name and by the
document kinds they handle. Availability is cached per extractor class
at first lookup; a ``refresh=True`` argument re-checks.

Any exception raised inside an extractor is caught and returned as
``ExtractionStatus.ERROR`` with a bounded message. This means the indexer
can call ``registry.extract(...)`` without its own try/except around the
call.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from ..database.enums import DocumentKind, ExtractionStatus
from .base import Extractor, empty_result
from .types import ExtractionResult, finalize_result


logger = logging.getLogger(__name__)


class ExtractorRegistry:
    def __init__(self) -> None:
        self._by_name: dict[str, type[Extractor]] = {}
        self._by_kind: dict[DocumentKind, type[Extractor]] = {}
        self._availability: dict[str, tuple[bool, str | None]] = {}

    # --- Registration --------------------------------------------------

    def register(self, extractor_cls: type[Extractor]) -> None:
        name = extractor_cls.name
        if not name:
            raise ValueError(f"{extractor_cls!r} has no 'name'")
        if name in self._by_name:
            raise ValueError(f"Extractor already registered: {name}")
        if not extractor_cls.document_kinds:
            raise ValueError(f"{extractor_cls!r} declares no document_kinds")

        self._by_name[name] = extractor_cls
        for kind in extractor_cls.document_kinds:
            if kind in self._by_kind:
                existing = self._by_kind[kind].name
                raise ValueError(
                    f"DocumentKind {kind.value} is already handled by "
                    f"extractor {existing}"
                )
            self._by_kind[kind] = extractor_cls
        self._availability.pop(name, None)

    def is_registered(self, name: str) -> bool:
        return name in self._by_name

    def registered_names(self) -> list[str]:
        return sorted(self._by_name.keys())

    # --- Availability --------------------------------------------------

    def availability(self, name: str, *, refresh: bool = False) -> tuple[bool, str | None]:
        extractor_cls = self._by_name.get(name)
        if extractor_cls is None:
            return False, f"extractor not registered: {name}"
        if not refresh and name in self._availability:
            return self._availability[name]
        result = extractor_cls.is_available()
        self._availability[name] = result
        return result

    def availability_report(self) -> dict[str, dict]:
        report: dict[str, dict] = {}
        for name, extractor_cls in self._by_name.items():
            available, reason = self.availability(name, refresh=True)
            report[name] = {
                "available": available,
                "reason": reason,
                "document_kinds": [k.value for k in extractor_cls.document_kinds],
                "requires": list(extractor_cls.requires),
            }
        return report

    def supports(self, document_kind: DocumentKind | str) -> bool:
        try:
            kind = document_kind if isinstance(document_kind, DocumentKind) else DocumentKind(document_kind)
        except ValueError:
            return False
        return kind in self._by_kind

    def supported_document_kinds(self) -> list[DocumentKind]:
        return sorted(self._by_kind.keys(), key=lambda k: k.value)

    # --- Extraction ----------------------------------------------------

    def extract(
        self,
        path: Path,
        document_kind: DocumentKind | str,
        *,
        max_chars: int,
        max_size_bytes: int,
    ) -> ExtractionResult:
        try:
            kind = document_kind if isinstance(document_kind, DocumentKind) else DocumentKind(document_kind)
        except ValueError:
            return empty_result(
                document_kind=document_kind,
                status=ExtractionStatus.UNSUPPORTED,
                error_message=f"unknown document kind: {document_kind}",
            )

        extractor_cls = self._by_kind.get(kind)
        if extractor_cls is None:
            return empty_result(
                document_kind=kind,
                status=ExtractionStatus.UNSUPPORTED,
                error_message=f"no extractor for {kind.value}",
            )

        available, reason = self.availability(extractor_cls.name)
        if not available:
            return empty_result(
                document_kind=kind,
                status=ExtractionStatus.UNSUPPORTED,
                error_message=reason or "extractor unavailable",
            )

        try:
            extractor = extractor_cls()
            result = extractor.extract(
                path,
                max_chars=max_chars,
                max_size_bytes=max_size_bytes,
            )
        except Exception as exc:
            logger.exception(
                "extractor.unexpected_error",
                extra={"extractor": extractor_cls.name, "path": str(path)[:200]},
            )
            return empty_result(
                document_kind=kind,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:500]}",
            )

        # Always ensure document_kind is set and totals are filled.
        if result.document_kind != kind.value:
            result.document_kind = kind.value
        return finalize_result(result)

    def register_all(self, extractors: Iterable[type[Extractor]]) -> int:
        count = 0
        for cls in extractors:
            self.register(cls)
            count += 1
        return count


# --- Default registry with all built-in extractors ---------------------

default_registry = ExtractorRegistry()


def _install_defaults() -> None:
    """Import and register all built-in extractors exactly once."""
    from .extractors.text import TextExtractor, MarkdownExtractor
    from .extractors.pdf import PdfExtractor
    from .extractors.docx import DocxExtractor
    from .extractors.xlsx import XlsxExtractor
    from .extractors.pptx import PptxExtractor
    from .extractors.structured import (
        CsvExtractor,
        JsonExtractor,
        XmlExtractor,
    )
    from .extractors.source import SourceCodeExtractor
    from .extractors.html import HtmlExtractor
    from .extractors.archive import ArchiveExtractor

    for cls in (
        PdfExtractor,
        DocxExtractor,
        XlsxExtractor,
        PptxExtractor,
        TextExtractor,
        MarkdownExtractor,
        CsvExtractor,
        JsonExtractor,
        XmlExtractor,
        HtmlExtractor,
        SourceCodeExtractor,
        ArchiveExtractor,
    ):
        if cls.name in default_registry._by_name:  # noqa: SLF001
            continue
        default_registry.register(cls)


_install_defaults()