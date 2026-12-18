"""Open the containing folder of a file in the OS file manager."""

from __future__ import annotations

import os
import subprocess
import sys

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...tools.base import (
    SideEffectKind,
    Tool,
    ToolContext,
    ToolPermanentError,
)
from ._helpers import path_scopes, resolve_path


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    folder: str
    opened: bool
    method: str


class OpenContainingFolderTool(Tool):
    id = "filesystem.open_containing_folder"
    name = "Open containing folder"
    description = (
        "Reveal the file in the OS file manager (Windows Explorer on "
        "Windows). If ``path`` is a directory, the directory itself is "
        "opened."
    )
    category = "filesystem"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 10.0
    input_schema = _Input  # type: ignore[assignment]
    output_schema = _Output  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        return path_scopes(cls.id, cls.category, arguments)

    async def execute(  # type: ignore[override]
        self, arguments: _Input, context: ToolContext
    ) -> _Output:
        resolved = resolve_path(
            arguments.path, context.settings.approved_roots, must_exist=True
        )
        folder = resolved if resolved.is_dir() else resolved.parent

        try:
            if sys.platform == "win32":
                if resolved.is_file():
                    subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
                else:
                    os.startfile(str(folder))  # type: ignore[attr-defined]
                method = "explorer"
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
                method = "open"
            else:
                subprocess.Popen(["xdg-open", str(folder)])
                method = "xdg-open"
        except OSError as exc:
            raise ToolPermanentError(
                f"Failed to open the folder: {type(exc).__name__}",
                code="open_failed",
            ) from exc

        return _Output(
            path=str(resolved),
            folder=str(folder),
            opened=True,
            method=method,
        )