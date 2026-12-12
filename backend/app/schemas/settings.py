"""User-editable settings schemas.

These schemas describe preferences the user can modify through the UI.
They are separate from the environment-driven :class:`app.config.Settings`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ThemeValue = Literal["light", "dark", "system"]


class UserSettingsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: ThemeValue = "system"
    active_model: str | None = None
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    context_length: int = Field(default=4096, ge=512, le=131072)
    selected_search_scopes: list[str] = Field(default_factory=list)


class UserSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: ThemeValue | None = None
    active_model: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    context_length: int | None = Field(default=None, ge=512, le=131072)
    selected_search_scopes: list[str] | None = None