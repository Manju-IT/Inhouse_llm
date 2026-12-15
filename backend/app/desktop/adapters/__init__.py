"""Registry of built-in application adapters.

Order matters: the first adapter whose ``can_handle`` returns ``True``
is used. Adapters for more specific apps (Word, Excel, VS Code) are
listed before generic ones (File Explorer, Notepad) so that, e.g., a
VS Code window that happens to have ``CabinetWClass`` as its class name
is matched by the VS Code adapter first.

If no adapter matches, the manager falls back to the generic DFS
traversal in :mod:`app.desktop.uia`.
"""

from __future__ import annotations

from ..contracts import WindowInfo
from .base import Adapter
from .file_explorer import FileExplorerAdapter
from .notepad import NotepadAdapter
from .office import (
    ExcelAdapter,
    OutlookAdapter,
    PowerPointAdapter,
    WordAdapter,
)
from .vscode import VSCodeAdapter


ADAPTERS: tuple[type[Adapter], ...] = (
    WordAdapter,
    ExcelAdapter,
    PowerPointAdapter,
    OutlookAdapter,
    VSCodeAdapter,
    FileExplorerAdapter,
    NotepadAdapter,
)


def find_adapter(window_info: WindowInfo) -> Adapter | None:
    """Return an adapter instance for ``window_info`` or ``None``."""
    for adapter_cls in ADAPTERS:
        try:
            if adapter_cls.can_handle(window_info):
                return adapter_cls()
        except Exception:
            continue
    return None


__all__ = [
    "ADAPTERS",
    "Adapter",
    "ExcelAdapter",
    "FileExplorerAdapter",
    "NotepadAdapter",
    "OutlookAdapter",
    "PowerPointAdapter",
    "VSCodeAdapter",
    "WordAdapter",
    "find_adapter",
]