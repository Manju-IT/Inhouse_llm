"""Wire schemas for the browser subsystem API.

The browser subsystem's internal types (``app.browser.types``) are
Pydantic models already. ``PageObservation`` is returned directly
without transformation — it is the source of truth. Request schemas are
declared here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..browser.types import (
    DownloadRecord,
    ElementInfo,
    PageObservation,
    TabInfo,
    TabState,
)


# --- Sessions ---------------------------------------------------------


class BrowserSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=200)
    profile_name: str = Field(default="default", max_length=100)
    headless: bool | None = None
    channel: str | None = Field(default=None, max_length=32)
    initial_url: str | None = Field(default=None, max_length=4000)


class BrowserSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: str
    label: str | None
    profile_name: str
    channel: str | None
    headless: bool
    user_agent: str | None
    started_at: datetime
    last_active_at: datetime
    closed_at: datetime | None
    exit_reason: str | None
    initial_url: str | None
    is_live: bool = False
    tabs: list[TabInfo] = Field(default_factory=list)
    active_tab_id: str | None = None


class BrowserSessionList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[BrowserSessionRead]
    total: int


# --- Tabs -------------------------------------------------------------


class BrowserTabList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    items: list[TabInfo]
    total: int
    active_tab_id: str | None


# --- Observe ----------------------------------------------------------


class ObserveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)


class ObserveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation: PageObservation


# --- Navigation -------------------------------------------------------


class NavigateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=4000)
    wait_until: str | None = Field(default=None, max_length=32)


# --- Element actions --------------------------------------------------


class ClickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)


class FillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    value: str = Field(min_length=0, max_length=20_000)


class SelectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    value: str = Field(min_length=1, max_length=2000)


class PressKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=1, max_length=64)


class ScrollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    direction: str = Field(default="down", max_length=16)
    amount_px: int = Field(default=600, ge=100, le=10_000)


# --- Screenshot -------------------------------------------------------


class ScreenshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    full_page: bool = False


class ScreenshotResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    mime: str
    data_base64: str
    truncated: bool
    size_bytes: int


# --- Downloads --------------------------------------------------------


class DownloadList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    items: list[DownloadRecord]
    total: int


class DownloadDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    download_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(description='"approved" or "denied"')


# --- Diagnostics ------------------------------------------------------


class BrowserAvailabilityRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    reason: str | None = None
    browser_version: str | None = None
    channel: str | None = None
    headless_default: bool
    details: dict[str, Any] = Field(default_factory=dict)


class ElementInfoRead(ElementInfo):
    """Wire alias for :class:`ElementInfo`. Re-declared for symmetry with
    other phases that keep a schema-layer type even when identical."""


class TabStateRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str
    state: TabState