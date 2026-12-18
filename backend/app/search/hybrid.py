"""Hybrid fusion of filename and content hits.

Reciprocal Rank Fusion (RRF) with a weighted blend. RRF is the standard
"combine ranked lists without calibration" algorithm; it needs no
probability model and behaves well when the input distributions differ
(which is exactly the case with BM25 vs. filename match scores).

We blend RRF with the weighted sum from :mod:`ranking`:

    combined = alpha * rrf_score + (1 - alpha) * weighted_score

``alpha`` comes from ``Settings.fusion_alpha`` (default 0.6), meaning
RRF (which emphasizes rank-order stability) dominates by default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .full_text import ContentHit
from .providers.base import SearchHit
from .ranking import (
    RankingContext,
    combine_scores,
    normalize_bm25,
)


_RRF_K = 60  # standard RRF constant


@dataclass
class FusedResult:
    path: str
    filename: str
    extension: str
    size_bytes: int
    modified_at: datetime | None
    file_kind: str
    document_kind: str
    score: float
    score_parts: dict[str, float]
    match_reasons: list[str] = field(default_factory=list)
    snippets: list[dict] = field(default_factory=list)
    indexed: bool = True
    last_indexed_at: datetime | None = None


def _key(path: str) -> str:
    return path


def fuse(
    *,
    filename_hits: list[SearchHit],
    content_hits: list[ContentHit],
    alpha: float,
    limit: int,
    context: RankingContext,
) -> list[FusedResult]:
    """Merge filename and content hits by path."""
    alpha = max(0.0, min(1.0, alpha))
    by_path: dict[str, FusedResult] = {}

    # --- Filename contributions ---------------------------------------
    # Sort so RRF ranks are meaningful.
    ordered_filename = sorted(
        filename_hits, key=lambda h: -h.provider_score
    )
    for rank, hit in enumerate(ordered_filename, start=1):
        rrf = 1.0 / (_RRF_K + rank)
        weighted, parts = combine_scores(
            filename_score=hit.provider_score,
            content_score=0.0,
            semantic_score=0.0,
            modified_at=hit.modified_at,
            context=context,
        )
        combined = alpha * rrf + (1.0 - alpha) * weighted
        existing = by_path.get(_key(hit.path))
        if existing is not None:
            existing.score += combined
            for k, v in parts.as_dict().items():
                existing.score_parts[k] = round(
                    existing.score_parts.get(k, 0.0) + v, 4
                )
            if hit.match_reason and hit.match_reason not in existing.match_reasons:
                existing.match_reasons.append(hit.match_reason)
            continue
        by_path[_key(hit.path)] = FusedResult(
            path=hit.path,
            filename=hit.filename,
            extension=hit.extension,
            size_bytes=hit.size_bytes,
            modified_at=hit.modified_at,
            file_kind=hit.file_kind,
            document_kind=hit.document_kind,
            score=combined,
            score_parts=parts.as_dict(),
            indexed=hit.provider != "live",
            match_reasons=[hit.match_reason] if hit.match_reason else [],
        )

    # --- Content contributions ----------------------------------------
    # Group content hits by path so multiple matching chunks compound.
    content_by_path: dict[str, list[ContentHit]] = {}
    for ch in content_hits:
        content_by_path.setdefault(ch.path, []).append(ch)

    # Rank each path by its best chunk (higher normalized bm25 = better).
    ranked_content = sorted(
        content_by_path.items(),
        key=lambda pair: -max(normalize_bm25(h.bm25_score) for h in pair[1]),
    )
    for rank, (path, chunks) in enumerate(ranked_content, start=1):
        rrf = 1.0 / (_RRF_K + rank)
        best = max(chunks, key=lambda h: normalize_bm25(h.bm25_score))
        content_score = normalize_bm25(best.bm25_score)
        weighted, parts = combine_scores(
            filename_score=0.0,
            content_score=content_score,
            semantic_score=0.0,
            modified_at=best.modified_at,
            context=context,
        )
        combined = alpha * rrf + (1.0 - alpha) * weighted
        existing = by_path.get(_key(path))
        if existing is not None:
            existing.score += combined
            for k, v in parts.as_dict().items():
                existing.score_parts[k] = round(
                    existing.score_parts.get(k, 0.0) + v, 4
                )
            if "content match" not in existing.match_reasons:
                existing.match_reasons.append("content match")
            # Snippets only for content hits.
            for ch in chunks[:3]:
                existing.snippets.append(
                    {
                        "location_label": ch.location_label,
                        "text": ch.snippet,
                        "char_start": 0,
                        "char_end": 0,
                    }
                )
            continue
        by_path[_key(path)] = FusedResult(
            path=path,
            filename=best.filename,
            extension=best.extension,
            size_bytes=best.size_bytes,
            modified_at=best.modified_at,
            file_kind=best.file_kind,
            document_kind=best.document_kind,
            score=combined,
            score_parts=parts.as_dict(),
            match_reasons=["content match"],
            snippets=[
                {
                    "location_label": ch.location_label,
                    "text": ch.snippet,
                    "char_start": 0,
                    "char_end": 0,
                }
                for ch in chunks[:3]
            ],
        )

    results = list(by_path.values())
    if context.sort_by == "modified_desc":
        results.sort(
            key=lambda r: r.modified_at or datetime.min,
            reverse=True,
        )
    elif context.sort_by == "size_desc":
        results.sort(key=lambda r: r.size_bytes, reverse=True)
    else:
        results.sort(key=lambda r: r.score, reverse=True)
    return results[:limit]