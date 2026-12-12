"""Typed records for the browser subsystem.

These are the types exchanged between the observer, the registry, the
manager, the operations layer, and the tool layer. The API layer
serializes them (see :mod:`app.schemas.browser`).

Naming conventions:

- ``tab_id`` is our own string identifier (e.g. ``"tab_0"``), not
  Playwright's internal ID. It is stable for the lifetime of a tab.
- ``observation_id`` is a fresh random hex string per observation. It
  is used together with an element's ``index`` to address elements.
- ``element.index`` is the position within the observation's flat
  element list, starting at 0.
- ``element.occurrence`` disambiguates elements that share the same
  ``(role, name)`` tuple on the page. It is used to build the
  Playwright locator (``locator.nth(occurrence)``).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TabState(str, Enum):
    LOADING = "loading"
    READY = "ready"
    NAVIGATING = "navigating"
    ERROR = "error"
    AUTH_REQUIRED = "auth_required"
    CLOSED = "closed"


class ElementRole(str, Enum):
    """Role hints derived from Playwright's accessibility primitives."""

    LINK = "link"
    BUTTON = "button"
    INPUT = "input"
    TEXTBOX = "textbox"
    COMBOBOX = "combobox"
    CHECKBOX = "checkbox"
    RADIO = "radio"
    TAB = "tab"
    MENUITEM = "menuitem"
    OPTION = "option"
    OTHER = "other"


class ElementInfo(BaseModel):
    """One interactive element captured in an observation."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0, description="Position in the observation's element list.")
    occurrence: int = Field(
        ge=0,
        description=(
            "Occurrence ordinal among elements with the same (role, name). "
            "Used to disambiguate Playwright locators."
        ),
    )
    role: ElementRole
    tag: str = Field(min_length=1, max_length=32)
    name: str = Field(default="", max_length=200)
    aria_label: str = Field(default="", max_length=200)
    placeholder: str = Field(default="", max_length=200)
    input_type: str | None = Field(default=None, max_length=32)
    href: str | None = Field(default=None, max_length=2000)
    disabled: bool = False
    checked: bool = False
    visible: bool = True
    box: dict[str, int] | None = None


class ElementDescriptor(BaseModel):
    """Everything the locator builder needs. A subset of :class:`ElementInfo`."""

    model_config = ConfigDict(extra="forbid")

    role: ElementRole
    tag: str
    name: str
    input_type: str | None
    occurrence: int
    href: str | None


class PageObservation(BaseModel):
    """Structured view of one page at one instant."""

    model_config = ConfigDict(extra="forbid")

    observation_id: str = Field(min_length=1, max_length=32)
    tab_id: str = Field(min_length=1, max_length=64)
    url: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=500)
    visible_text: str = ""
    elements: list[ElementInfo] = Field(default_factory=list)
    captured_at: datetime
    truncated_elements: bool = False
    truncated_text: bool = False
    is_authenticated: bool | None = None


class TabInfo(BaseModel):
    """Current state of one tab."""

    model_config = ConfigDict(extra="forbid")

    tab_id: str
    url: str = ""
    title: str = ""
    state: TabState = TabState.READY
    is_active: bool = False
    created_at: datetime
    last_observation_id: str | None = None


class ActionResult(BaseModel):
    """Outcome of a browser action."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    action: str
    message: str = ""
    tab_id: str | None = None
    observation: PageObservation | None = None
    error_code: str | None = None


class DownloadRecord(BaseModel):
    """Metadata for a tracked download."""

    model_config = ConfigDict(extra="forbid")

    download_id: str
    tab_id: str | None
    url: str
    suggested_filename: str
    saved_path: str | None = None
    size_bytes: int | None = None
    approved: bool = False
    status: Literal["pending", "approved", "saved", "denied", "failed"] = "pending"
    error_message: str | None = None
    created_at: datetime