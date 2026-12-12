"""Centralized tool registry.

The registry stores tool **classes**. It enforces unique identifiers and
provides discovery used by the planner and the API. It does not execute
tools — that is :mod:`app.tools.executor`.

A single module-level :data:`default_registry` is created for the
application. Initial tools are registered at startup via
``register_initial_tools(default_registry)``.
"""

from __future__ import annotations

import logging
from typing import Iterable

from .base import Tool


logger = logging.getLogger(__name__)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, type[Tool]] = {}

    def register(self, tool_cls: type[Tool]) -> None:
        if not getattr(tool_cls, "id", None):
            raise ValueError(f"Tool {tool_cls!r} is missing an 'id'.")
        if tool_cls.id in self._tools:
            raise ValueError(f"Tool already registered: {tool_cls.id}")
        self._tools[tool_cls.id] = tool_cls
        logger.info(
            "tool.registered",
            extra={
                "tool_id": tool_cls.id,
                "category": tool_cls.category,
                "risk": tool_cls.risk.value,
            },
        )

    def unregister(self, tool_id: str) -> None:
        self._tools.pop(tool_id, None)

    def get(self, tool_id: str) -> type[Tool] | None:
        return self._tools.get(tool_id)

    def require(self, tool_id: str) -> type[Tool]:
        tool = self._tools.get(tool_id)
        if tool is None:
            raise KeyError(f"Tool not registered: {tool_id}")
        return tool

    def list_all(self) -> list[type[Tool]]:
        return sorted(self._tools.values(), key=lambda t: t.id)

    def list_by_category(self, category: str) -> list[type[Tool]]:
        return [t for t in self.list_all() if t.category == category]

    def list_ids(self) -> list[str]:
        return sorted(self._tools.keys())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, tool_id: str) -> bool:
        return tool_id in self._tools

    def iter_tools(self) -> Iterable[type[Tool]]:
        return self._tools.values()


default_registry = ToolRegistry()