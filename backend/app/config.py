"""Central configuration for PersonalOS AI.

Phase 4 additions:

- indexing / extraction / search / semantic-search bounds.
- approved roots remains the absolute filesystem boundary; SearchRoot
  rows must live within it.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import platformdirs
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


APP_NAME: str = "PersonalOS AI"
APP_SLUG: str = "personalos-ai"


def _default_data_dir() -> Path:
    return Path(platformdirs.user_data_dir(APP_SLUG, appauthor=None))


def _default_approved_roots() -> list[Path]:
    home = Path.home()
    result: list[Path] = []
    for name in ("Documents", "Downloads"):
        candidate = home / name
        if candidate.is_dir():
            try:
                result.append(candidate.resolve())
            except OSError:
                continue
    return result


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        env_prefix="PERSONALOS_",
        env_nested_delimiter="__",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Identity ------------------------------------------------------
    app_name: str = APP_NAME
    app_version: str = "0.1.0"
    environment: str = "local"

    # --- Network -------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ]
    )

    # --- Storage -------------------------------------------------------
    data_dir: Path = Field(default_factory=_default_data_dir)
    database_filename: str = "personalos.db"
    storage_dirname: str = "storage"
    cache_dirname: str = "cache"
    attachments_dirname: str = "attachments"
    browser_profiles_dirname: str = "browser_profiles"
    logs_dirname: str = "logs"

    # --- Logging -------------------------------------------------------
    logging_level: str = "INFO"

    # --- Local AI ------------------------------------------------------
    ollama_base_url: str = "http://127.0.0.1:11434"
    default_model: str | None = None
    ollama_request_timeout_seconds: float = Field(default=120.0, gt=0.0)

    # --- Filesystem permission boundary --------------------------------
    approved_roots: list[Path] = Field(default_factory=_default_approved_roots)

    # --- Execution bounds (agent) --------------------------------------
    max_concurrent_tasks: int = Field(default=2, ge=1, le=16)
    max_tool_iterations: int = Field(default=12, ge=1, le=100)
    max_execution_seconds: int = Field(default=300, ge=10, le=3600)
    tool_timeout_seconds: float = Field(default=60.0, gt=0.0)
    task_queue_poll_seconds: float = Field(default=0.5, gt=0.0)

    # --- Feature flags -------------------------------------------------
    enable_browser_automation: bool = False
    enable_desktop_automation: bool = False
    enable_voice: bool = False
    enable_semantic_search: bool = False

    # --- Phase 4: indexing ---------------------------------------------
    indexing_enabled: bool = True
    watch_enabled: bool = True
    index_max_file_size_bytes: int = Field(
        default=50 * 1024 * 1024, ge=1024
    )
    index_max_extracted_chars: int = Field(
        default=500_000, ge=1000
    )
    index_chunk_size_chars: int = Field(default=1500, ge=200, le=10000)
    index_chunk_overlap_chars: int = Field(default=200, ge=0, le=2000)
    index_batch_size: int = Field(default=50, ge=1, le=1000)
    index_poll_seconds: float = Field(default=1.0, gt=0.0)
    index_extractor_timeout_seconds: float = Field(default=30.0, gt=0.0)
    index_max_archive_entries: int = Field(default=500, ge=1, le=10000)
    index_max_archive_total_bytes: int = Field(
        default=200 * 1024 * 1024, ge=1024
    )

    # --- Phase 4: watch ------------------------------------------------
    watch_debounce_seconds: float = Field(default=2.0, gt=0.0)
    watch_queue_max: int = Field(default=500, ge=1, le=10000)
    watch_reconcile_interval_seconds: float = Field(default=300.0, gt=0.0)

    # --- Phase 4: search -----------------------------------------------
    search_provider: str = "auto"  # "auto" | "python" | "everything"
    everything_es_path: str | None = None  # path to es.exe if installed
    search_default_limit: int = Field(default=50, ge=1, le=1000)
    search_max_limit: int = Field(default=500, ge=1, le=10000)
    search_max_filename_scan: int = Field(default=50_000, ge=100, le=1_000_000)

    # --- Phase 4: semantic ---------------------------------------------
    embedding_model: str | None = None  # falls back to ModelPreference
    embedding_batch_size: int = Field(default=16, ge=1, le=256)
    embedding_max_chars_per_chunk: int = Field(default=8000, ge=100, le=100_000)
    semantic_top_k: int = Field(default=30, ge=1, le=500)
    fusion_alpha: float = Field(default=0.6, ge=0.0, le=1.0)

    # --- Validators ----------------------------------------------------
    @field_validator("approved_roots", mode="after")
    @classmethod
    def _normalize_approved_roots(cls, value: list[Path]) -> list[Path]:
        resolved: list[Path] = []
        seen: set[str] = set()
        for item in value:
            try:
                rp = Path(item).expanduser().resolve()
            except OSError:
                continue
            key = str(rp).lower()
            if key in seen:
                continue
            seen.add(key)
            resolved.append(rp)
        return resolved

    @field_validator("allowed_origins", mode="after")
    @classmethod
    def _normalize_origins(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            normalized = item.strip().rstrip("/")
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(normalized)
        return result

    @field_validator("logging_level", mode="after")
    @classmethod
    def _normalize_logging_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        return normalized if normalized in allowed else "INFO"

    @field_validator("search_provider", mode="after")
    @classmethod
    def _normalize_search_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        return normalized if normalized in {"auto", "python", "everything"} else "auto"

    # --- Derived paths -------------------------------------------------
    @property
    def database_path(self) -> Path:
        return self.data_dir / self.database_filename

    @property
    def storage_dir(self) -> Path:
        return self.data_dir / self.storage_dirname

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / self.cache_dirname

    @property
    def attachments_dir(self) -> Path:
        return self.data_dir / self.attachments_dirname

    @property
    def browser_profiles_dir(self) -> Path:
        return self.data_dir / self.browser_profiles_dirname

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / self.logs_dirname

    def ensure_directories(self) -> None:
        for path in (
            self.data_dir,
            self.storage_dir,
            self.cache_dir,
            self.attachments_dir,
            self.browser_profiles_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()