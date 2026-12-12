"""Structured-data extractors: CSV, JSON, XML.

All three read the file as text and reformat it so that FTS5 indexes the
values in a way that a human would recognize.

- CSV: rows become pipe-separated lines.
- JSON: pretty-printed with ``indent=2`` and truncated to ``max_chars``.
- XML: pretty-printed with ``xml.dom.minidom``; text nodes are extracted
  and labelled by tag where possible.
"""

from __future__ import annotations

import csv
import io
import json
import xml.dom.minidom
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


def _read_bytes_capped(path: Path, max_bytes: int) -> bytes:
    data = b""
    with path.open("rb") as fh:
        while len(data) < max_bytes:
            chunk = fh.read(65536)
            if not chunk:
                break
            data += chunk
    return data


class CsvExtractor(Extractor):
    name = "csv"
    document_kinds = (DocumentKind.CSV,)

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
                document_kind=DocumentKind.CSV,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.CSV,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            data = _read_bytes_capped(path, min(max_size_bytes, 16 * 1024 * 1024))
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.CSV,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )

        text, _enc = decode_bytes(data)
        if not text.strip():
            return empty_result(
                document_kind=DocumentKind.CSV, status=ExtractionStatus.EMPTY
            )

        reader = csv.reader(io.StringIO(text))
        lines: list[str] = []
        total = 0
        truncated = False
        for row in reader:
            line = " | ".join(cell for cell in row if cell)
            if not line:
                continue
            lines.append(line)
            total += len(line) + 1
            if total >= max_chars:
                truncated = True
                break

        combined = "\n".join(lines)
        sections = split_text_sections(combined, max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.CSV.value,
                sections=sections,
                truncated=truncated,
            )
        )


class JsonExtractor(Extractor):
    name = "json"
    document_kinds = (DocumentKind.JSON,)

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
                document_kind=DocumentKind.JSON,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.JSON,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            data = _read_bytes_capped(path, min(max_size_bytes, 16 * 1024 * 1024))
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.JSON,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )

        text, _enc = decode_bytes(data)
        if not text.strip():
            return empty_result(
                document_kind=DocumentKind.JSON, status=ExtractionStatus.EMPTY
            )

        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return empty_result(
                document_kind=DocumentKind.JSON,
                status=ExtractionStatus.ERROR,
                error_message=f"invalid JSON: {exc.msg}",
            )

        try:
            pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
        except (TypeError, ValueError):
            pretty = text

        truncated = len(pretty) > max_chars
        sections = split_text_sections(pretty[:max_chars], max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.JSON.value,
                sections=sections,
                truncated=truncated,
            )
        )


class XmlExtractor(Extractor):
    name = "xml"
    document_kinds = (DocumentKind.XML,)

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
                document_kind=DocumentKind.XML,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.XML,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            data = _read_bytes_capped(path, min(max_size_bytes, 16 * 1024 * 1024))
        except OSError as exc:
            return empty_result(
                document_kind=DocumentKind.XML,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: read failed",
            )

        text, _enc = decode_bytes(data)
        if not text.strip():
            return empty_result(
                document_kind=DocumentKind.XML, status=ExtractionStatus.EMPTY
            )

        try:
            dom = xml.dom.minidom.parseString(text)
            pretty = dom.toprettyxml(indent="  ")
        except Exception:
            # Malformed XML — fall back to raw text so the user can still
            # search for strings.
            pretty = text

        truncated = len(pretty) > max_chars
        sections = split_text_sections(pretty[:max_chars], max_chars)
        return finalize_result(
            ExtractionResult(
                status=ExtractionStatus.SUCCESS,
                document_kind=DocumentKind.XML.value,
                sections=sections,
                truncated=truncated,
            )
        )