"""Schemas for model management endpoints (provider status, discovery,
model selection, configuration).

These mirror, but do not import, the shapes in :mod:`app.llm.contracts`.
The mirroring is intentional: the LLM package is free to change internal
types without churning the HTTP contract, and vice-versa. Conversion is
done explicitly in the service layer (Part 3).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


ProviderId = Literal["ollama"]


class ModelCapabilitiesRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text_generation: bool | None = None
    streaming: bool | None = None
    tool_calling: bool | None = None
    structured_output: bool | None = None
    vision: bool | None = None
    embeddings: bool | None = None
    reasoning: bool | None = None
    known_limitations: tuple[str, ...] = ()


class ModelMetadataRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    name: str
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    size_bytes: int | None = None
    modified_at: str | None = None
    context_length: int | None = None
    capabilities: ModelCapabilitiesRead = Field(default_factory=ModelCapabilitiesRead)


class ModelListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    models: list[ModelMetadataRead]
    discovered_at: datetime | None = None
    source: Literal["live", "cache", "empty"] = "cache"


class ProviderStatusRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    reachable: bool
    version: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class ActiveModelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # ``None`` clears the active model. An empty string is rejected to
    # avoid ambiguity with "unset".
    chat_model: str | None = Field(default=None, max_length=200)


class ModelPreferencesRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    chat_model: str | None = None
    planner_model: str | None = None
    embedding_model: str | None = None
    vision_model: str | None = None
    temperature: float | None = None
    context_length: int | None = None
    output_limit: int | None = None
    request_timeout_seconds: float | None = None
    keep_alive: str | None = None
    capability_overrides: dict[str, dict[str, Any]] | None = None


class ModelPreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_model: str | None = Field(default=None, max_length=200)
    planner_model: str | None = Field(default=None, max_length=200)
    embedding_model: str | None = Field(default=None, max_length=200)
    vision_model: str | None = Field(default=None, max_length=200)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    context_length: int | None = Field(default=None, ge=256, le=131072)
    output_limit: int | None = Field(default=None, ge=1, le=32768)
    request_timeout_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)
    keep_alive: str | None = Field(default=None, max_length=32)
    capability_overrides: dict[str, dict[str, Any]] | None = None


class ProviderConfigRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    enabled: bool
    base_url: str | None = None
    request_timeout_seconds: float | None = None
    concurrency_limit: int
    keep_alive: str | None = None


class ProviderConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    base_url: str | None = Field(default=None, max_length=500)
    request_timeout_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)
    concurrency_limit: int | None = Field(default=None, ge=1, le=16)
    keep_alive: str | None = Field(default=None, max_length=32)


class RuntimeInfoRead(BaseModel):
    """Best-effort runtime resource information.

    No fabricated metrics: every value is either measured by the manager
    or omitted (``None``) when unavailable.
    """

    model_config = ConfigDict(extra="forbid")

    active_inference: dict[str, int]
    concurrency_limit: dict[str, int]
    pending_cancellations: int
    last_discovery_at: dict[str, str]