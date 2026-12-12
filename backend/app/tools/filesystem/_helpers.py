"""Shared helpers for filesystem tools."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from ...errors import ValidationAppError
from ...security.paths import PathValidationError, validate_under_roots
from ...tools.base import Tool, ToolPermanentError
from ...tools.registry import ToolRegistry


def resolve_path(
    path: str,
    roots: list[Path],
    *,
    must_exist: bool = True,
    must_be_file: bool = False,
    must_be_dir: bool = False,
) -> Path:
    try:
        return validate_under_roots(
            Path(path),
            roots,
            must_exist=must_exist,
            must_be_file=must_be_file,
            must_be_dir=must_be_dir,
        )
    except PathValidationError as exc:
        raise ToolPermanentError(
            f"Path rejected: {exc.message}",
            code=exc.code,
        ) from exc
    except ValidationAppError as exc:  # pragma: no cover - defensive
        raise ToolPermanentError(
            str(exc), code=getattr(exc, "code", "path_error")
        ) from exc


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def path_scopes(tool_id: str, category: str, arguments: BaseModel | None) -> list[str]:
    """Return scope candidates prefixed with the resolved path, if any."""
    if arguments is not None and hasattr(arguments, "path"):
        try:
            resolved = str(Path(getattr(arguments, "path")).expanduser().resolve())
        except OSError:
            resolved = ""
        if resolved:
            return [
                f"tool:{tool_id}:{resolved}",
                f"tool:{tool_id}",
                f"category:{category}",
            ]
    return [f"tool:{tool_id}", f"category:{category}"]


def register_all(
    registry: ToolRegistry, tool_classes: tuple[type[Tool], ...]
) -> int:
    count = 0
    for cls in tool_classes:
        if cls.id in registry:
            continue
        registry.register(cls)
        count += 1
    return count