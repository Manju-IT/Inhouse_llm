"""Central configuration for PersonalOS AI.

Phase 7 adds a ``desktop_*`` settings block. Everything else is
unchanged from Phase 6.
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


def _default_protected_windows() -> list[str]:
    """Window titles that must never be automated.

    These are always protected regardless of user config. The user can
    add more via ``PERSONALOS_DESKTOP_PROTECTED_WINDOW_TITLES`` but
    cannot remove these.
    """
    return [
        "User Account Control",
        "Windows Security",
        "Security and Maintenance",
        "TrustedInstaller",
    ]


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
    browser_downloads_dirname: str = "browser_downloads"
    logs_dirname: str = "logs"

    # --- Logging -------------------------------------------------------
    logging_level: str = "INFO"

    # --- Local AI ------------------------------------------------------
    ollama_cpu_only: bool = True
    ollama_agent_context: int = Field(default=2048, ge=1024, le=32768)
    ollama_agent_keep_alive: str = "30m"
    ollama_base_url: str = "http://127.0.0.1:11434"
    default_model: str | None = None
    ollama_request_timeout_seconds: float = Field(default=120.0, gt=0.0)
    agent_planner_timeout_seconds: float = Field(default=180.0, ge=10.0, le=3600.0)

    # --- Filesystem permission boundary --------------------------------
    approved_roots: list[Path] = Field(default_factory=_default_approved_roots)

    # --- Execution bounds (agent) --------------------------------------
    max_concurrent_tasks: int = Field(default=2, ge=1, le=16)
    max_tool_iterations: int = Field(default=20, ge=1, le=100)
    max_execution_seconds: int = Field(default=600, ge=10, le=3600)
    tool_timeout_seconds: float = Field(default=60.0, gt=0.0)
    task_queue_poll_seconds: float = Field(default=0.5, gt=0.0)

    # --- Feature flags -------------------------------------------------
    enable_browser_automation: bool = False
    enable_desktop_automation: bool = False
    enable_voice: bool = False
    enable_semantic_search: bool = False

    # --- Phase 4 -------------------------------------------------------
    indexing_enabled: bool = True
    watch_enabled: bool = True
    index_max_file_size_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    index_max_extracted_chars: int = Field(default=500_000, ge=1000)
    index_chunk_size_chars: int = Field(default=1500, ge=200, le=10000)
    index_chunk_overlap_chars: int = Field(default=200, ge=0, le=2000)
    index_batch_size: int = Field(default=50, ge=1, le=1000)
    index_poll_seconds: float = Field(default=1.0, gt=0.0)
    index_extractor_timeout_seconds: float = Field(default=30.0, gt=0.0)
    index_max_archive_entries: int = Field(default=500, ge=1, le=10000)
    index_max_archive_total_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    watch_debounce_seconds: float = Field(default=2.0, gt=0.0)
    watch_queue_max: int = Field(default=500, ge=1, le=10000)
    watch_reconcile_interval_seconds: float = Field(default=300.0, gt=0.0)
    search_provider: str = "auto"
    everything_es_path: str | None = None
    search_default_limit: int = Field(default=50, ge=1, le=1000)
    search_max_limit: int = Field(default=500, ge=1, le=10000)
    search_max_filename_scan: int = Field(default=50_000, ge=100, le=1_000_000)
    embedding_model: str | None = None
    embedding_batch_size: int = Field(default=16, ge=1, le=256)
    embedding_max_chars_per_chunk: int = Field(default=8000, ge=100, le=100_000)
    semantic_top_k: int = Field(default=30, ge=1, le=500)
    fusion_alpha: float = Field(default=0.6, ge=0.0, le=1.0)

    # --- Phase 5 -------------------------------------------------------
    browser_channel: str | None = None
    browser_headless: bool = False
    browser_navigation_timeout_seconds: float = Field(default=30.0, gt=0.0)
    browser_action_timeout_seconds: float = Field(default=15.0, gt=0.0)
    browser_max_observation_elements: int = Field(default=400, ge=10, le=2000)
    browser_max_observation_text_chars: int = Field(default=5000, ge=200, le=50_000)
    browser_max_download_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    browser_user_agent_suffix: str = "PersonalOS-AI/0.1"
    browser_allowed_download_extensions: list[str] | None = None

    # --- Phase 6 -------------------------------------------------------
    integrations_enabled: bool = True
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    microsoft_oauth_client_id: str | None = None
    microsoft_oauth_client_secret: str | None = None
    microsoft_oauth_tenant: str = "common"
    oauth_callback_host: str = "127.0.0.1"
    oauth_callback_port: int = Field(default=8765, ge=1, le=65535)
    oauth_callback_path_prefix: str = "/api/v1/integrations/oauth/callback"
    oauth_state_ttl_seconds: int = Field(default=600, ge=30, le=3600)
    keyring_service_prefix: str = "personalos-ai"
    attachment_max_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    attachment_allowed_extensions: list[str] | None = None
    email_default_limit: int = Field(default=25, ge=1, le=100)
    email_max_limit: int = Field(default=200, ge=1, le=500)
    email_body_max_chars: int = Field(default=200_000, ge=1000)
    drive_default_limit: int = Field(default=25, ge=1, le=100)
    drive_max_limit: int = Field(default=200, ge=1, le=500)
    drive_export_max_bytes: int = Field(default=100 * 1024 * 1024, ge=1024)
    calendar_default_limit: int = Field(default=50, ge=1, le=200)

    # --- Phase 7: desktop ---------------------------------------------
    desktop_approval_timeout_seconds: int = Field(default=900, ge=30, le=7200)
    desktop_action_timeout_seconds: float = Field(default=15.0, gt=0.0)
    desktop_max_uia_elements: int = Field(default=800, ge=20, le=5000)
    desktop_window_search_max: int = Field(default=500, ge=10, le=5000)
    desktop_screenshot_max_bytes: int = Field(
        default=20 * 1024 * 1024, ge=1024
    )
    # Phase 8B: local-only visible text recognition. The executable is
    # chosen by local configuration, never by a model or a tool argument.
    desktop_ocr_enabled: bool = True
    desktop_ocr_auto_fallback: bool = True
    # Phase 8D: explicit approval required for every visual pointer click.
    desktop_visual_actions_enabled: bool = True
    desktop_ocr_executable: Path | None = None
    desktop_ocr_language: str = Field(default="eng", pattern=r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+){0,3}$", max_length=80)
    desktop_ocr_timeout_seconds: float = Field(default=12.0, ge=2, le=30)
    desktop_ocr_max_pixels: int = Field(default=8_500_000, ge=100_000, le=16_000_000)
    desktop_foreground_required: bool = True
    desktop_focus_wait_seconds: float = Field(default=30.0, ge=0.0, le=60.0)
    desktop_emergency_stop_duration_seconds: float = Field(
        default=30.0, gt=0.0, le=3600.0
    )
    desktop_allowed_executables: list[str] | None = None
    desktop_protected_window_titles: list[str] = Field(
        default_factory=_default_protected_windows
    )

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

    @field_validator("browser_channel", mode="after")
    @classmethod
    def _normalize_browser_channel(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if normalized in {"", "bundled", "chromium", "none"}:
            return None
        return normalized if normalized in {"chrome", "msedge"} else None

    @field_validator("microsoft_oauth_tenant", mode="after")
    @classmethod
    def _normalize_microsoft_tenant(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized in {"common", "organizations", "consumers"}:
            return normalized
        return value.strip()

    @field_validator("oauth_callback_path_prefix", mode="after")
    @classmethod
    def _normalize_callback_prefix(cls, value: str) -> str:
        normalized = value.strip() or "/api/v1/integrations/oauth/callback"
        if not normalized.startswith("/"):
            normalized = "/" + normalized
        return normalized.rstrip("/")

    @field_validator("desktop_allowed_executables", mode="after")
    @classmethod
    def _normalize_allowed_executables(
        cls, value: list[str] | None
    ) -> list[str] | None:
        if value is None:
            return None
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            try:
                path = Path(item).expanduser().resolve()
            except OSError:
                continue
            key = str(path).lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(str(path))
        return result or None

    @field_validator("desktop_protected_window_titles", mode="after")
    @classmethod
    def _merge_protected_windows(cls, value: list[str]) -> list[str]:
        mandatory = _default_protected_windows()
        combined = list(value)
        for title in mandatory:
            if not any(t.lower() == title.lower() for t in combined):
                combined.append(title)
        return combined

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
    def browser_downloads_dir(self) -> Path:
        return self.data_dir / self.browser_downloads_dirname

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / self.logs_dirname

    def oauth_callback_url(self, provider: str) -> str:
        return (
            f"http://{self.oauth_callback_host}:{self.oauth_callback_port}"
            f"{self.oauth_callback_path_prefix}/{provider}"
        )

    def google_oauth_configured(self) -> bool:
        return bool(self.google_oauth_client_id and self.google_oauth_client_secret)

    def microsoft_oauth_configured(self) -> bool:
        return bool(self.microsoft_oauth_client_id)

    def ensure_directories(self) -> None:
        for path in (
            self.data_dir,
            self.storage_dir,
            self.cache_dir,
            self.attachments_dir,
            self.browser_profiles_dir,
            self.browser_downloads_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()