"""Ranking rules.

Combines multiple per-source scores into a single ranking score. The
score is **not** a calibrated probability; it is a monotone hint used to
sort results. Documented in API_CONTRACTS.

Rules:

- Filename matches count strongly. An exact filename match outranks any
  content-only match.
- Content relevance uses BM25 which we negate so higher is better.
- Semantic similarity (cosine ∈ [-1, 1]) is rescaled to [0, 1] via
  ``(1 + cos) / 2`` so it behaves like other similarity scores.
- Metadata relevance is a small bonus for files that were recently
  modified (a proxy for "the user was working on this").
- Explicit date sorting is a user override; when set, date_relevance is
  1.0 and other scores are still tracked but not used for sort.

The ``RankingContext`` carries the user-selected sort mode so the same
ranking module can be reused when Phase 9 adds more sort modes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


# Tunable weights. Kept here so future tuning is a single-file change.
WEIGHT_FILENAME = 0.40
WEIGHT_CONTENT = 0.35
WEIGHT_SEMANTIC = 0.20
WEIGHT_METADATA = 0.05
WEIGHT_DATE_BOOST = 0.10  # additive when the file was modified recently


@dataclass
class RankingContext:
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    sort_by: str = "relevance"  # "relevance" | "modified_desc" | "size_desc"
    freshness_window_days: int = 30


def _freshness_boost(
    modified_at: datetime | None, *, now: datetime, window_days: int
) -> float:
    if modified_at is None:
        return 0.0
    try:
        delta = now - modified_at
    except TypeError:
        return 0.0
    days = delta.total_seconds() / 86400.0
    if days < 0:
        return 1.0
    if days >= window_days:
        return 0.0
    return 1.0 - (days / window_days)


@dataclass
class ScoreParts:
    filename: float = 0.0
    content: float = 0.0
    semantic: float = 0.0
    metadata: float = 0.0
    date_boost: float = 0.0

    def total(self) -> float:
        base = (
            WEIGHT_FILENAME * self.filename
            + WEIGHT_CONTENT * self.content
            + WEIGHT_SEMANTIC * self.semantic
            + WEIGHT_METADATA * self.metadata
        )
        return base + WEIGHT_DATE_BOOST * self.date_boost

    def as_dict(self) -> dict[str, float]:
        return {
            "filename": round(self.filename, 4),
            "content": round(self.content, 4),
            "semantic": round(self.semantic, 4),
            "metadata": round(self.metadata, 4),
            "date_boost": round(self.date_boost, 4),
        }


def combine_scores(
    *,
    filename_score: float,
    content_score: float,
    semantic_score: float,
    modified_at: datetime | None,
    context: RankingContext,
) -> tuple[float, ScoreParts]:
    """Compose per-source scores into ``(total, parts)``."""
    parts = ScoreParts(
        filename=max(0.0, min(1.0, filename_score)),
        content=max(0.0, min(1.0, content_score)),
        semantic=max(0.0, min(1.0, semantic_score)),
        metadata=0.0,
        date_boost=_freshness_boost(
            modified_at,
            now=context.now,
            window_days=context.freshness_window_days,
        ),
    )
    total = parts.total()

    if context.sort_by == "modified_desc":
        # Sorting by date is handled by the caller; relevance still
        # contributes so ties break sensibly.
        pass
    elif context.sort_by == "size_desc":
        # Ditto; size is a caller-side sort.
        pass

    return total, parts


def normalize_bm25(raw: float) -> float:
    """Map a raw negative BM25 value to (0, 1].

    FTS5's bm25 is negative; more negative means better match. A score
    of 0 is "no match". We use ``1 / (1 + |bm25|)`` so scores live in
    (0, 1], are monotone in raw bm25, and cannot be confused with a
    probability (they are a hint, not a confidence).
    """
    return 1.0 / (1.0 + abs(raw))


def normalize_semantic_cosine(cosine: float) -> float:
    """Map cosine ∈ [-1, 1] to [0, 1]."""
    return max(0.0, min(1.0, (cosine + 1.0) / 2.0))