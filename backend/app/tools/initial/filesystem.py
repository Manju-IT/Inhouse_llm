"""Filesystem tools.

All paths are validated against ``settings.approved_roots`` via
:func:`app.security.paths.validate_under_roots`, which resolves symlinks
and junctions and compares case-insensitively on Windows. A path outside
the approved roots fails with ``path_not_permitted``.

- ``filesystem.list_roots``     — enumerate approved roots.
- ``filesystem.list_directory`` — non-recursive listing of an approved dir.
- ``filesystem.file_metadata``  — stat an approved file.
- ``filesystem.open_file``      — open a non-executable approved file via
                                  the OS default handler.

``open_file`` refuses to launch executables, scripts, and Windows
shortcuts. Those must be opened manually.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...errors import ValidationAppError
from ...security.paths import PathValidationError, validate_under_roots
from ..base import (
    SideEffectKind,
    Tool,
    ToolContext,
    ToolPermanentError,
)


_MAX_LISTING_ENTRIES = 500


_BLOCKED_EXTENSIONS = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".com",
        ".scr",
        ".msi",
        ".ps1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".jar",
        ".lnk",
        ".wsf",
        ".wsh",
        ".hta",
    }
)


def _resolve_path_argument(
    path: str,
    roots: list[Path],
    *,
    must_exist: bool = True,
    must_be_dir: bool = False,
    must_be_file: bool = False,
) -> Path:
    try:
        return validate_under_roots(
            Path(path),
            roots,
            must_exist=must_exist,
            must_be_dir=must_be_dir,
            must_be_file=must_be_file,
        )
    except PathValidationError as exc:
        raise ToolPermanentError(
            f"Path rejected: {exc.message}",
            code=exc.code,
        ) from exc
    except ValidationAppError as exc:  # pragma: no cover - defensive
        raise ToolPermanentError(str(exc), code=getattr(exc, "code", "path_error")) from exc


def _isoformat(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


# --- filesystem.list_roots --------------------------------------------


class ListRootsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roots: list[str]
    count: int


class ListApprovedRootsTool(Tool):
    id = "filesystem.list_roots"
    name = "List approved filesystem roots"
    description = (
        "Return the directories the user has approved for filesystem access. "
        "Every other filesystem tool will reject paths outside these roots."
    )
    category = "filesystem"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 3.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

    output_schema = ListRootsOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: BaseModel, context: ToolContext
    ) -> ListRootsOutput:
        roots = [str(p) for p in context.settings.approved_roots]
        return ListRootsOutput(roots=roots, count=len(roots))


# --- filesystem.list_directory ----------------------------------------


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    path: str
    is_directory: bool
    size_bytes: int | None = None
    modified_at: str | None = None


class ListDirectoryOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    entries: list[DirectoryEntry]
    count: int
    truncated: bool


class ListDirectoryTool(Tool):
    id = "filesystem.list_directory"
    name = "List directory contents"
    description = (
        "Return the immediate (non-recursive) contents of a directory under "
        "the approved roots. Hidden entries are skipped by default."
    )
    category = "filesystem"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 10.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

        path: str = Field(min_length=1, max_length=4000)
        include_hidden: bool = False
        limit: int = Field(default=200, ge=1, le=_MAX_LISTING_ENTRIES)

    output_schema = ListDirectoryOutput  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        if arguments is not None and hasattr(arguments, "path"):
            try:
                resolved = str(Path(arguments.path).expanduser().resolve())
            except OSError:
                resolved = ""
            if resolved:
                return [
                    f"tool:{cls.id}:{resolved}",
                    f"tool:{cls.id}",
                    f"category:{cls.category}",
                ]
        return [f"tool:{cls.id}", f"category:{cls.category}"]

    async def execute(  # type: ignore[override]
        self, arguments: "ListDirectoryTool.input_schema", context: ToolContext
    ) -> ListDirectoryOutput:
        resolved = _resolve_path_argument(
            arguments.path,
            context.settings.approved_roots,
            must_exist=True,
            must_be_dir=True,
        )
        entries: list[DirectoryEntry] = []
        truncated = False
        try:
            with os.scandir(resolved) as iterator:
                for entry in iterator:
                    if not arguments.include_hidden and entry.name.startswith("."):
                        continue
                    if len(entries) >= arguments.limit:
                        truncated = True
                        break
                    try:
                        stat_result = entry.stat(follow_symlinks=False)
                        is_dir = entry.is_dir(follow_symlinks=False)
                        size = None if is_dir else stat_result.st_size
                        modified = _isoformat(stat_result.st_mtime)
                    except OSError:
                        continue
                    entries.append(
                        DirectoryEntry(
                            name=entry.name,
                            path=str(Path(entry.path)),
                            is_directory=is_dir,
                            size_bytes=size,
                            modified_at=modified,
                        )
                    )
        except PermissionError as exc:
            raise ToolPermanentError(
                "Permission denied by the operating system.", code="permission_denied"
            ) from exc

        entries.sort(key=lambda e: (not e.is_directory, e.name.lower()))
        return ListDirectoryOutput(
            path=str(resolved),
            entries=entries,
            count=len(entries),
            truncated=truncated,
        )


# --- filesystem.file_metadata ----------------------------------------


class FileMetadataOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    is_file: bool
    is_directory: bool
    size_bytes: int
    created_at: str | None = None
    modified_at: str | None = None
    accessed_at: str | None = None


class FileMetadataTool(Tool):
    id = "filesystem.file_metadata"
    name = "File metadata"
    description = "Return stat information for an approved file or directory."
    category = "filesystem"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 5.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

        path: str = Field(min_length=1, max_length=4000)

    output_schema = FileMetadataOutput  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        if arguments is not None and hasattr(arguments, "path"):
            try:
                resolved = str(Path(arguments.path).expanduser().resolve())
            except OSError:
                resolved = ""
            if resolved:
                return [
                    f"tool:{cls.id}:{resolved}",
                    f"tool:{cls.id}",
                    f"category:{cls.category}",
                ]
        return [f"tool:{cls.id}", f"category:{cls.category}"]

    async def execute(  # type: ignore[override]
        self, arguments: "FileMetadataTool.input_schema", context: ToolContext
    ) -> FileMetadataOutput:
        resolved = _resolve_path_argument(
            arguments.path,
            context.settings.approved_roots,
            must_exist=True,
        )
        try:
            stat_result = resolved.stat()
        except OSError as exc:
            raise ToolPermanentError(
                f"Could not stat the path: {type(exc).__name__}",
                code="stat_failed",
            ) from exc

        created = None
        if sys.platform == "win32":
            try:
                created = _isoformat(resolved.stat().st_ctime)
            except OSError:
                created = None

        return FileMetadataOutput(
            path=str(resolved),
            is_file=resolved.is_file(),
            is_directory=resolved.is_dir(),
            size_bytes=stat_result.st_size,
            created_at=created,
            modified_at=_isoformat(stat_result.st_mtime),
            accessed_at=_isoformat(stat_result.st_atime),
        )


# --- filesystem.open_file --------------------------------------------


class OpenFileOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    opened: bool
    method: str


class OpenFileTool(Tool):
    id = "filesystem.open_file"
    name = "Open file in default application"
    description = (
        "Open a non-executable approved file using the operating system's "
        "default handler. Executables, scripts, installers, and Windows "
        "shortcuts are refused."
    )
    category = "filesystem"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 10.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

        path: str = Field(min_length=1, max_length=4000)

    output_schema = OpenFileOutput  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        if arguments is not None and hasattr(arguments, "path"):
            try:
                resolved = str(Path(arguments.path).expanduser().resolve())
            except OSError:
                resolved = ""
            if resolved:
                return [
                    f"tool:{cls.id}:{resolved}",
                    f"tool:{cls.id}",
                    f"category:{cls.category}",
                ]
        return [f"tool:{cls.id}", f"category:{cls.category}"]

    async def execute(  # type: ignore[override]
        self, arguments: "OpenFileTool.input_schema", context: ToolContext
    ) -> OpenFileOutput:
        resolved = _resolve_path_argument(
            arguments.path,
            context.settings.approved_roots,
            must_exist=True,
            must_be_file=True,
        )
        ext = resolved.suffix.lower()
        if ext in _BLOCKED_EXTENSIONS:
            raise ToolPermanentError(
                f"Refusing to open {ext} files automatically. Open it manually.",
                code="refused_executable",
            )

        try:
            if sys.platform == "win32":
                os.startfile(str(resolved))  # type: ignore[attr-defined]
                method = "os.startfile"
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(resolved)])
                method = "subprocess:open"
            else:
                subprocess.Popen(["xdg-open", str(resolved)])
                method = "subprocess:xdg-open"
        except OSError as exc:
            raise ToolPermanentError(
                f"Failed to open the file: {type(exc).__name__}",
                code="open_failed",
            ) from exc

        return OpenFileOutput(path=str(resolved), opened=True, method=method)