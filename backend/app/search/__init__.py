"""Local search package.

Composes four capabilities over the Phase 4 index:

- **Filename search** — via :mod:`.providers` (Python native over
  ``indexed_files``, or Everything CLI when installed).
- **Content search** — FTS5 full-text via :mod:`.full_text`.
- **Semantic search** — optional cosine similarity over
  ``chunk_embeddings`` via :mod:`.semantic`.
- **Hybrid** — rank fusion in :mod:`.hybrid`.

The public entry point is :class:`SearchService` in :mod:`.service`.
"""

from __future__ import annotations

from .service import SearchService
from .providers.registry import ProviderRegistry
from .ranking import RankingContext


__all__ = [
    "ProviderRegistry",
    "RankingContext",
    "SearchService",
]