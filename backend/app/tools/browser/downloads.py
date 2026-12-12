"""Download tools: list, open."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ...browser.types import DownloadRecord
from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    check_browser_available,
    require_running,
    session_running_state,
)


def _is_running(context: ToolContext) -> tuple[bool, str | None]:
    mgr = context.services.browser_manager
    if mgr is None:
        return False, "browser manager not initialized"
    return session_running_state(mgr)


# --- browser.list_downloads -------------------------------------------


class _ListDownloadsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str | None = Field(default=None, max_length=64)


class _ListDownloadsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None
    items: list[DownloadRecord]
    total: int


class BrowserListDownloadsTool(Tool):
    id = "browser.list_downloads"
    name = "List browser downloads"
    description = (
        "Return download records from the current session: URL, "
        "suggested filename, saved path (if any), size, and status."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 10.0
    input_schema = _ListDownloadsInput  # type: ignore[assignment]
    output_schema = _ListDownloadsOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ListDownloadsInput, context: ToolContext
    ) -> _ListDownloadsOutput:
        mgr = require_running(context)
        items = mgr.list_downloads(arguments.tab_id)
        return _ListDownloadsOutput(
            session_id=mgr.session_public_id(),
            items=items,
            total=len(items),
        )


# --- browser.open_download --------------------------------------------


class _OpenDownloadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    download_id: str = Field(min_length=1, max_length=64)


class _OpenDownloadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    download_id: str
    saved_path: str
    opened: bool
    method: str


class BrowserOpenDownloadTool(Tool):
    id = "browser.open_download"
    name = "Open a downloaded file"
    description = (
        "Open a saved download using the OS default handler. Only "
        "downloads in the ``saved`` state can be opened. The saved path "
        "is inside the application's downloads directory."
    )
    category = "browser"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 10.0
    input_schema = _OpenDownloadInput  # type: ignore[assignment]
    output_schema = _OpenDownloadOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return available, reason
        return _is_running(context)

    async def execute(  # type: ignore[override]
        self, arguments: _OpenDownloadInput, context: ToolContext
    ) -> _OpenDownloadOutput:
        mgr = require_running(context)
        record = mgr.get_download(arguments.download_id)
        if record is None:
            raise ToolPermanentError(
                f"Unknown download: {arguments.download_id}",
                code="unknown_download",
            )
        if record.status != "saved" or not record.saved_path:
            raise ToolPermanentError(
                f"Download is not in a savable state ({record.status}).",
                code="not_saved",
            )
        path = Path(record.saved_path)
        if not path.is_file():
            raise ToolPermanentError(
                "The saved file is no longer on disk.",
                code="file_missing",
            )
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # type: ignore[attr-defined]
                method = "os.startfile"
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
                method = "open"
            else:
                subprocess.Popen(["xdg-open", str(path)])
                method = "xdg-open"
        except OSError as exc:
            raise ToolPermanentError(
                f"Failed to open: {type(exc).__name__}",
                code="open_failed",
            ) from exc

        return _OpenDownloadOutput(
            download_id=record.download_id,
            saved_path=str(path),
            opened=True,
            method=method,
        )