"""Filesystem storage service.

Ensures runtime directories exist, exposes typed path accessors, and reports
free space. Used at startup and by API endpoints that need to show storage
state in the UI.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings


@dataclass(frozen=True)
class StorageReport:
    data_dir: Path
    database_path: Path
    storage_dir: Path
    cache_dir: Path
    attachments_dir: Path
    browser_profiles_dir: Path
    logs_dir: Path
    free_bytes: int | None
    total_bytes: int | None


class StorageService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def ensure_layout(self) -> None:
        self.settings.ensure_directories()

    def report(self) -> StorageReport:
        data_dir = self.settings.data_dir
        try:
            usage = shutil.disk_usage(str(data_dir))
            free_bytes = usage.free
            total_bytes = usage.total
        except OSError:
            free_bytes = None
            total_bytes = None
        return StorageReport(
            data_dir=data_dir,
            database_path=self.settings.database_path,
            storage_dir=self.settings.storage_dir,
            cache_dir=self.settings.cache_dir,
            attachments_dir=self.settings.attachments_dir,
            browser_profiles_dir=self.settings.browser_profiles_dir,
            logs_dir=self.settings.logs_dir,
            free_bytes=free_bytes,
            total_bytes=total_bytes,
        )