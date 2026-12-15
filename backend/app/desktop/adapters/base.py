"""Base class for application-specific adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from ..contracts import ControlInfo, WindowInfo


class Adapter(ABC):
    """An adapter produces a curated control list for a known app.

    ``can_handle`` inspects the window metadata (class name, process name,
    title) and returns ``True`` when this adapter should be tried. The
    check is cheap — pure string matching. If multiple adapters match,
    the first one in the registry order wins; the registry is ordered
    most-specific first.

    ``observe`` walks the UIA tree starting at ``root`` and returns
    ``(adapter_name, controls)``. Returning ``None`` tells the manager to
    fall back to the generic traversal. Returning an empty list is
    distinct — it says "this is definitely the app, and it has no
    interactive controls right now".
    """

    name: ClassVar[str]

    @classmethod
    @abstractmethod
    def can_handle(cls, window_info: WindowInfo) -> bool:
        raise NotImplementedError

    @abstractmethod
    def observe(
        self, root
    ) -> tuple[str, list[ControlInfo]] | None:
        raise NotImplementedError