"""Filesystem discovery, type detection, and safety helpers.

Phase 4 adds filesystem search, document extraction, and local indexing.
This package contains the *provider-agnostic* primitives that every
filesystem surface (indexer, search providers, tools, and API endpoints)
uses:

- :mod:`.types`           shared dataclasses and protocols.
- :mod:`.type_detection`  extension → file kind / document kind mapping.
- :mod:`.safety`          exclusion rules and size/attribute helpers.
- :mod:`.drives`          drive discovery and user folder enumeration.

Nothing here talks to the database or the agent. Higher layers compose
these primitives.
"""

from __future__ import annotations

from .type_detection import detect_from_path
from .types import (
    DiscoveredFile,
    DriveInfo,
    FileKindInfo,
    SearchRootSpec,
    UserFolder,
)

__all__ = [
    "DiscoveredFile",
    "DriveInfo",
    "FileKindInfo",
    "SearchRootSpec",
    "UserFolder",
    "detect_from_path",
]