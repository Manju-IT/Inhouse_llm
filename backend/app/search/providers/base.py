"""Search provider protocol and shared types.

Providers are responsible for **filename** matching only. Content
(FTS5) and semantic matching live in their own modules. This keeps each
provider small and testable.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

from ...database.enums import DocumentKind, FileKind


class SearchCancelToken:
    __slots__ = ("_cancelled",)

    def __init__(self) -> None:
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled


@dataclass
class SearchHit:
    path: str
    filename: str
    extension: str
    size_bytes: int
    modified_at: datetime | None
    file_kind: str
    document_kind: str
    provider_score: float = 0.0
    provider: str = ""
    match_reason: str = ""


@dataclass
class SearchFilters:
    """Filters applied to every provider and to the FTS5/semantic paths."""

    file_kinds: tuple[str, ...] | None = None
    document_kinds: tuple[str, ...] | None = None
    extensions: tuple[str, ...] | None = None
    search_root_ids: tuple[int, ...] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    min_size_bytes: int | None = None
    max_size_bytes: int | None = None

    def matches_kind(self, file_kind: str, document_kind: str) -> bool:
        if self.file_kinds is not None and file_kind not in self.file_kinds:
            return False
        if (
            self.document_kinds is not None
            and document_kind not in self.document_kinds
        ):
            return False
        return True


class SearchProvider(ABC):
    name: str

    @abstractmethod
    def is_available(self) -> tuple[bool, str | None]:
        """Return ``(available, reason_if_not)``."""

    @abstractmethod
    async def search(
        self,
        *,
        query: str,
        filters: SearchFilters,
        limit: int,
        cancel: SearchCancelToken | None = None,
    ) -> AsyncIterator[SearchHit]:
        """Yield hits up to ``limit``.

        Implementations should check ``cancel.is_cancelled()`` at least
        once per iteration and return early if cancelled.
        """
        raise NotImplementedError
        # Silence linters: the abstractmethod decorator prevents direct
        # instantiation; this yield is unreachable.
        yield SearchHit(  # pragma: no cover
            path="", filename="", extension="", size_bytes=0,
            modified_at=None, file_kind="", document_kind="",
        )


# --- Scoring helpers shared by providers -------------------------------


_WORD_SPLIT = re.compile(r"[^A-Za-z0-9]+")


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _WORD_SPLIT.split(text) if t]


def filename_match_score(query: str, filename: str, extension: str) -> tuple[float, str]:
    """Return ``(score, reason)`` for how well ``filename`` matches ``query``.

    Rules:

    - Exact filename (case-insensitive) match → 1.0
    - Exact stem match (filename without extension) → 0.9
    - All query tokens are prefixes of words in filename → 0.75
    - All query tokens appear anywhere in filename → 0.6
    - Any query token appears → 0.3
    - Otherwise → 0.0
    """
    q = query.strip().lower()
    if not q:
        return 0.0, ""

    fname = filename.lower()
    stem = fname
    if extension and fname.endswith(extension):
        stem = fname[: -len(extension)]

    if q == fname:
        return 1.0, "exact filename"
    if q == stem:
        return 0.9, "exact stem"

    q_tokens = tokenize(query)
    if not q_tokens:
        return 0.0, ""

    f_tokens = tokenize(stem)
    if q_tokens and all(
        any(ft.startswith(qt) for ft in f_tokens) for qt in q_tokens
    ):
        return 0.75, "prefix match"
    if all(qt in fname for qt in q_tokens):
        return 0.6, "partial match"
    if any(qt in fname for qt in q_tokens):
        return 0.3, "token match"

    return 0.0, ""


def path_display(path: str) -> str:
    return str(Path(path))