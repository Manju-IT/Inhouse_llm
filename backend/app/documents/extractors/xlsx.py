"""Excel (``.xlsx``) extractor using ``openpyxl`` in read-only mode.

One section per sheet. Rows are formatted as pipe-separated values so
that the FTS5 tokenizer sees the cell boundaries. Stops as soon as
``max_chars`` is reached; the remaining sheets are not opened.
"""

from __future__ import annotations

from pathlib import Path

from ...database.enums import DocumentKind, ExtractionStatus
from ..base import Extractor, empty_result, size_exceeded, split_text_sections
from ..types import ExtractedSection, ExtractionResult, finalize_result


class XlsxExtractor(Extractor):
    name = "xlsx"
    document_kinds = (DocumentKind.XLSX,)
    requires = ("openpyxl",)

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
                document_kind=DocumentKind.XLSX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: stat failed",
            )
        if exceeded:
            return empty_result(
                document_kind=DocumentKind.XLSX,
                status=ExtractionStatus.TOO_LARGE,
                error_message=f"file exceeds {max_size_bytes} bytes",
            )

        try:
            from openpyxl import load_workbook  # type: ignore
        except ImportError:
            return empty_result(
                document_kind=DocumentKind.XLSX,
                status=ExtractionStatus.UNSUPPORTED,
                error_message="openpyxl is not installed",
            )

        workbook = None
        try:
            workbook = load_workbook(
                filename=str(path), read_only=True, data_only=True
            )
        except Exception as exc:
            return empty_result(
                document_kind=DocumentKind.XLSX,
                status=ExtractionStatus.ERROR,
                error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
            )

        try:
            sheet_names = list(workbook.sheetnames)
            sections: list[ExtractedSection] = []
            total_chars = 0
            truncated = False

            for sheet_name in sheet_names:
                if total_chars >= max_chars:
                    truncated = True
                    break
                sheet = workbook[sheet_name]
                rows: list[str] = []
                for row in sheet.iter_rows(values_only=True):
                    if row is None:
                        continue
                    cells = [str(c) if c is not None else "" for c in row]
                    line = " | ".join(cells).strip()
                    if line:
                        rows.append(line)
                    # Bound per-sheet accumulation to avoid holding a
                    # single huge sheet fully in memory.
                    if sum(len(r) for r in rows) > max_chars:
                        break
                sheet_text = "\n".join(rows)
                if not sheet_text:
                    continue
                remaining = max_chars - total_chars
                if remaining <= 0:
                    truncated = True
                    break
                sheet_sections = split_text_sections(
                    sheet_text, remaining, location_label=f"sheet {sheet_name}"
                )
                sections.extend(sheet_sections)
                total_chars += sum(len(s.text) for s in sheet_sections)
                if total_chars >= max_chars and sheet_name != sheet_names[-1]:
                    truncated = True

            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.SUCCESS,
                    document_kind=DocumentKind.XLSX.value,
                    sections=sections,
                    sheet_count=len(sheet_names),
                    truncated=truncated,
                )
            )
        finally:
            try:
                workbook.close()
            except Exception:
                pass