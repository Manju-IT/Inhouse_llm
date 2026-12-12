"""Document service.

Wraps :class:`ExtractorRegistry` with:

- Path validation against approved roots.
- Optional "prefer index" reading (fast path for already-indexed files
  whose fingerprint is unchanged).
- Bounded section-matching reads.
- A small document comparison function.

The service holds no per-call state. Read tools call it once and discard
the result.
"""

from __future__ import annotations

import asyncio
import difflib
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import ExtractionStatus
from ..database.repositories import FileChunkRepository, IndexedFileRepository
from ..documents.registry import ExtractorRegistry
from ..documents.types import ExtractedSection, ExtractionResult, finalize_result
from ..errors import ValidationAppError
from ..filesystem.type_detection import detect_from_path
from ..indexing.fingerprint import compute_file_fingerprint_from_stat
from ..security.paths import PathValidationError, validate_under_roots


logger = logging.getLogger(__name__)


@dataclass
class CompareResult:
    path_a: str
    path_b: str
    length_a: int
    length_b: int
    similarity: float
    common_prefix_chars: int
    common_suffix_chars: int
    sample_diffs: list[str]


class DocumentService:
    def __init__(
        self,
        *,
        settings: Settings,
        extractor_registry: ExtractorRegistry,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.settings = settings
        self.registry = extractor_registry
        self.session_factory = session_factory

    # ------------------------------------------------------------------
    # Extract
    # ------------------------------------------------------------------

    async def extract(
        self,
        path: str,
        *,
        prefer_index: bool = True,
        max_chars: int | None = None,
    ) -> tuple[ExtractionResult, Path]:
        """Extract ``path``. Returns ``(result, resolved_path)``.

        Raises :class:`PathValidationError` if ``path`` is not under an
        approved root, or :class:`ValidationAppError` if the file does
        not exist.
        """
        resolved = self._resolve(path)
        if not resolved.is_file():
            raise ValidationAppError(
                "The path is not a file.", details={"reason": "not_a_file"}
            )

        cap = max_chars or self.settings.index_max_extracted_chars

        if prefer_index:
            cached = await self._try_index(resolved, max_chars=cap)
            if cached is not None:
                return cached, resolved

        doc_kind = detect_from_path(resolved).document_kind
        result = await asyncio.to_thread(
            self.registry.extract,
            resolved,
            doc_kind,
            max_chars=cap,
            max_size_bytes=self.settings.index_max_file_size_bytes,
        )
        return result, resolved

    def _resolve(self, path: str) -> Path:
        try:
            return validate_under_roots(
                Path(path),
                self.settings.approved_roots,
                must_exist=True,
            )
        except PathValidationError as exc:
            raise exc

    async def _try_index(
        self, resolved: Path, *, max_chars: int
    ) -> ExtractionResult | None:
        """Return an extraction reconstructed from the index, or ``None``."""
        try:
            stat_result = resolved.stat()
        except OSError:
            return None
        fingerprint = compute_file_fingerprint_from_stat(stat_result)
        async with self.session_factory() as session:
            file_repo = IndexedFileRepository(session)
            row = await file_repo.get_by_path(str(resolved))
            if row is None:
                return None
            if row.file_fingerprint != fingerprint:
                return None
            if row.status != "indexed":
                return None
            if row.truncated and row.char_count >= max_chars:
                # Still fine to return; the caller's cap may be smaller.
                pass
            chunk_repo = FileChunkRepository(session)
            chunks = await chunk_repo.list_for_file(row.id)
            if not chunks:
                # Indexed but no chunks (e.g. unsupported format). Do not
                # misrepresent this as a success; fall through to extract.
                return None

            sections = [
                ExtractedSection(
                    text=c.text,
                    location_label=c.location_label,
                    char_start=c.char_start,
                    char_end=c.char_end,
                )
                for c in chunks
            ]
            # Apply max_chars bound by truncating the last section.
            out: list[ExtractedSection] = []
            total = 0
            for s in sections:
                if total >= max_chars:
                    break
                remaining = max_chars - total
                if len(s.text) <= remaining:
                    out.append(s)
                    total += len(s.text)
                else:
                    out.append(
                        ExtractedSection(
                            text=s.text[:remaining],
                            location_label=s.location_label,
                            char_start=s.char_start,
                            char_end=s.char_start + remaining,
                        )
                    )
                    total += remaining
                    break

            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.SUCCESS,
                    document_kind=row.document_kind,
                    sections=out,
                    page_count=row.page_count,
                    sheet_count=row.sheet_count,
                    slide_count=row.slide_count,
                    language=row.language,
                    truncated=row.truncated,
                )
            )

    # ------------------------------------------------------------------
    # Read sections matching hints
    # ------------------------------------------------------------------

    async def read_matching_sections(
        self,
        path: str,
        hints: list[str],
        *,
        max_chars: int = 50_000,
    ) -> tuple[list[ExtractedSection], Path, ExtractionResult]:
        result, resolved = await self.extract(path)
        if not result.is_success:
            return [], resolved, result
        if not hints:
            return result.sections[:1], resolved, result

        needle_list = [h.strip().lower() for h in hints if h.strip()]
        matched: list[ExtractedSection] = []
        total = 0
        for section in result.sections:
            label = (section.location_label or "").lower()
            if any(needle in label for needle in needle_list):
                if total + len(section.text) > max_chars:
                    remaining = max_chars - total
                    if remaining > 0:
                        matched.append(
                            ExtractedSection(
                                text=section.text[:remaining],
                                location_label=section.location_label,
                                char_start=section.char_start,
                                char_end=section.char_start + remaining,
                            )
                        )
                    break
                matched.append(section)
                total += len(section.text)
        return matched, resolved, result

    # ------------------------------------------------------------------
    # Compare
    # ------------------------------------------------------------------

    async def compare(
        self,
        path_a: str,
        path_b: str,
        *,
        max_chars: int = 100_000,
    ) -> CompareResult:
        result_a, resolved_a = await self.extract(path_a)
        result_b, resolved_b = await self.extract(path_b)

        text_a = "\n\n".join(s.text for s in result_a.sections)[:max_chars]
        text_b = "\n\n".join(s.text for s in result_b.sections)[:max_chars]

        # Tokenize by line for difflib; keeps runs cheap on big files.
        lines_a = text_a.splitlines()
        lines_b = text_b.splitlines()
        matcher = difflib.SequenceMatcher(a=lines_a, b=lines_b, autojunk=False)
        similarity = round(float(matcher.ratio()), 4)

        common_prefix = 0
        for i in range(min(len(lines_a), len(lines_b))):
            if lines_a[i] == lines_b[i]:
                common_prefix += len(lines_a[i]) + 1
            else:
                break
        common_suffix = 0
        for i in range(1, min(len(lines_a), len(lines_b)) + 1):
            if lines_a[-i] == lines_b[-i]:
                common_suffix += len(lines_a[-i]) + 1
            else:
                break

        sample_diffs: list[str] = []
        try:
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag == "equal":
                    continue
                if tag == "replace":
                    old = " / ".join(lines_a[i1:i2])[:400]
                    new = " / ".join(lines_b[j1:j2])[:400]
                    sample_diffs.append(f"~ {old}\n  → {new}")
                elif tag == "delete":
                    old = " / ".join(lines_a[i1:i2])[:400]
                    sample_diffs.append(f"- {old}")
                elif tag == "insert":
                    new = " / ".join(lines_b[j1:j2])[:400]
                    sample_diffs.append(f"+ {new}")
                if len(sample_diffs) >= 5:
                    break
        except Exception:  # pragma: no cover - defensive
            sample_diffs = []

        return CompareResult(
            path_a=str(resolved_a),
            path_b=str(resolved_b),
            length_a=len(text_a),
            length_b=len(text_b),
            similarity=similarity,
            common_prefix_chars=common_prefix,
            common_suffix_chars=common_suffix,
            sample_diffs=sample_diffs,
        )