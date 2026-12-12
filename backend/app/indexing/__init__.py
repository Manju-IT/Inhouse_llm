"""Local filesystem indexing.

Composed of four small, testable primitives plus the orchestration on top:

- :mod:`.walker`     — sync generator over approved files.
- :mod:`.chunker`    — split ``ExtractedSection`` lists into chunks.
- :mod:`.fingerprint` — cheap stat fingerprint and text hash.
- :mod:`.indexer`    — runs full and incremental passes.
- :mod:`.service`    — API/worker/watcher-facing wrapper.
- :mod:`.watcher`    — optional ``watchdog`` integration.
"""

from __future__ import annotations

from .chunker import chunk_sections
from .fingerprint import compute_file_fingerprint, hash_text
from .indexer import Indexer, IndexOutcome
from .service import IndexService, SummarySnapshot
from .walker import WalkCancelToken, walk_root


__all__ = [
    "IndexOutcome",
    "IndexService",
    "Indexer",
    "SummarySnapshot",
    "WalkCancelToken",
    "chunk_sections",
    "compute_file_fingerprint",
    "hash_text",
    "walk_root",
]