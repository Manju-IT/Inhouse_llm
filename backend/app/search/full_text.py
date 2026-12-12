"""FTS5-backed content search.

Builds a MATCH query from user input with **strict sanitization**:

- Word tokens are extracted and wrapped in double quotes with internal
  double quotes doubled.
- Explicitly quoted phrases in the user's query become single phrase
  tokens.
- Tokens are joined with AND by default; when AND returns zero results,
  the service retries with OR (see :func:`execute_match`).

Snippet generation uses FTS5's ``snippet()`` function, which highlights
the match in context — no reinvention of snippet logic.

Scoring uses ``bm25()``, which FTS5 returns as a negative float where
lower (more negative) is better. We negate it so higher is better,
consistent with the ranking module.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .providers.base import SearchCancelToken, SearchFilters


logger = logging.getLogger(__name__)


_PHRASE_RE = re.compile(r'"([^"]*)"')
_WORD_RE = re.compile(r"[A-Za-z0-9_]+|[\u0080-\uFFFF]+")


@dataclass
class ContentHit:
    file_id: int
    chunk_id: int
    path: str
    filename: str
    extension: str
    size_bytes: int
    modified_at: datetime | None
    file_kind: str
    document_kind: str
    location_label: str | None
    snippet: str
    bm25_score: float


def sanitize_query(query: str) -> list[str]:
    """Return a list of FTS5 phrase tokens extracted from ``query``.

    Quoted phrases in the user's input become single tokens; everything
    else is tokenized on word boundaries. Tokens shorter than 2 chars
    are dropped (they match nothing useful and blow up query size).
    """
    tokens: list[str] = []
    remaining = query
    # Extract quoted phrases first.
    for match in _PHRASE_RE.finditer(query):
        phrase = match.group(1).strip()
        if len(phrase) >= 2:
            tokens.append(phrase)
        remaining = remaining.replace(match.group(0), " ")

    # Tokenize the unquoted remainder.
    for word in _WORD_RE.findall(remaining):
        if len(word) >= 2:
            tokens.append(word)
    return tokens


def build_match_expression(tokens: Sequence[str], *, operator: str = "AND") -> str:
    if not tokens:
        return ""
    quoted = ['"' + t.replace('"', '""') + '"' for t in tokens]
    return f" {operator} ".join(quoted)


# SQL uses named bindings for :match, :limit, and the optional filters.
_BASE_SQL = """
SELECT
    f.id            AS file_id,
    fc.id           AS chunk_id,
    f.path          AS path,
    f.filename      AS filename,
    f.extension     AS extension,
    f.size_bytes    AS size_bytes,
    f.modified_at   AS modified_at,
    f.file_kind     AS file_kind,
    f.document_kind AS document_kind,
    fc.location_label AS location_label,
    snippet(file_chunks_fts, 0, '<mark>', '</mark>', '…', 32) AS snippet,
    bm25(file_chunks_fts) AS bm25
FROM file_chunks_fts
JOIN file_chunks fc ON fc.rowid = file_chunks_fts.rowid
JOIN indexed_files f ON f.id = fc.file_id
WHERE file_chunks_fts MATCH :match
  AND f.status = 'indexed'
"""


async def execute_match(
    *,
    session: AsyncSession,
    tokens: Sequence[str],
    filters: SearchFilters,
    limit: int,
    operator: str = "AND",
    cancel: SearchCancelToken | None = None,
) -> list[ContentHit]:
    if not tokens:
        return []
    match_expr = build_match_expression(tokens, operator=operator)
    if not match_expr:
        return []
    if cancel is not None and cancel.is_cancelled():
        return []

    sql = _BASE_SQL
    params: dict = {"match": match_expr, "limit": limit}

    if filters.file_kinds is not None:
        sql += " AND f.file_kind IN :file_kinds"
        params["file_kinds"] = tuple(filters.file_kinds)
    if filters.document_kinds is not None:
        sql += " AND f.document_kind IN :document_kinds"
        params["document_kinds"] = tuple(filters.document_kinds)
    if filters.extensions is not None:
        sql += " AND f.extension IN :extensions"
        params["extensions"] = tuple(e.lower() for e in filters.extensions)
    if filters.search_root_ids is not None:
        sql += " AND f.search_root_id IN :root_ids"
        params["root_ids"] = tuple(filters.search_root_ids)
    if filters.modified_after is not None:
        sql += " AND f.modified_at >= :modified_after"
        params["modified_after"] = filters.modified_after
    if filters.modified_before is not None:
        sql += " AND f.modified_at <= :modified_before"
        params["modified_before"] = filters.modified_before
    if filters.min_size_bytes is not None:
        sql += " AND f.size_bytes >= :min_size"
        params["min_size"] = filters.min_size_bytes
    if filters.max_size_bytes is not None:
        sql += " AND f.size_bytes <= :max_size"
        params["max_size"] = filters.max_size_bytes

    sql += " ORDER BY bm25(file_chunks_fts) LIMIT :limit"

    try:
        result = await session.execute(text(sql), params)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "fts.query_failed", extra={"error": type(exc).__name__}
        )
        return []

    hits: list[ContentHit] = []
    for row in result.mappings():
        if cancel is not None and cancel.is_cancelled():
            break
        try:
            bm25_raw = float(row["bm25"])
        except (TypeError, ValueError):
            bm25_raw = 0.0
        hits.append(
            ContentHit(
                file_id=int(row["file_id"]),
                chunk_id=int(row["chunk_id"]),
                path=str(row["path"]),
                filename=str(row["filename"]),
                extension=str(row["extension"]),
                size_bytes=int(row["size_bytes"]),
                modified_at=row["modified_at"],
                file_kind=str(row["file_kind"]),
                document_kind=str(row["document_kind"]),
                location_label=row["location_label"],
                snippet=str(row["snippet"] or ""),
                bm25_score=-bm25_raw,  # negate so higher is better
            )
        )
    return hits


async def search_content(
    *,
    session: AsyncSession,
    query: str,
    filters: SearchFilters,
    limit: int,
    cancel: SearchCancelToken | None = None,
) -> list[ContentHit]:
    """Search content. Tries AND first, falls back to OR when empty."""
    tokens = sanitize_query(query)
    if not tokens:
        return []
    hits = await execute_match(
        session=session,
        tokens=tokens,
        filters=filters,
        limit=limit,
        operator="AND",
        cancel=cancel,
    )
    if hits or len(tokens) == 1:
        return hits
    return await execute_match(
        session=session,
        tokens=tokens,
        filters=filters,
        limit=limit,
        operator="OR",
        cancel=cancel,
    )