"""Shared dataclasses and protocols for filesystem operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class DriveInfo:
    """A mounted drive."""

    path: str
    label: str | None
    filesystem: str | None
    total_bytes: int | None
    free_bytes: int | None
    is_removable: bool


@dataclass(frozen=True)
class UserFolder:
    """One of the standard user folders (Documents, Downloads, ...)."""

    kind: str
    path: Path
    exists: bool


@dataclass(frozen=True)
class FileKindInfo:
    """Result of :func:`app.filesystem.type_detection.detect_from_path`."""

    file_kind: str
    document_kind: str
    extension: str
    language: str | None = None


@dataclass(frozen=True)
class DiscoveredFile:
    """A file discovered during a traversal."""

    path: Path
    size_bytes: int
    modified_at: datetime | None
    extension: str
    file_kind: str
    document_kind: str
    language: str | None = None


@dataclass(frozen=True)
class SearchRootSpec:
    """Runtime shape of a search root (mirrors the ORM row sans ids)."""

    path: Path
    enabled: bool
    recursive: bool
    follow_symlinks: bool
    include_hidden: bool
    include_extensions: tuple[str, ...] | None
    exclude_directories: tuple[str, ...] | None
    exclude_extensions: tuple[str, ...] | None
    extra: dict[str, Any] = field(default_factory=dict)


class DirectoryWalker(Protocol):
    """Protocol for a filesystem walker (Python native or Everything)."""

    name: str

    def is_available(self) -> bool: ...

    async def walk(
        self, spec: SearchRootSpec, cancel: "CancelToken | None" = None
    ):  # pragma: no cover - protocol shape only
        ...


class CancelToken(Protocol):
    def is_cancelled(self) -> bool: ...