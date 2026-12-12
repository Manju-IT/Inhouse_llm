"""Typed contracts for local model providers.

These types are provider-agnostic. They are the only shapes that the
agent, the services, and the API layer ever see. Concrete providers
(Ollama today, others later) translate between their wire formats and
these types.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


ChatRole = Literal["system", "user", "assistant", "tool"]
StreamEventKind = Literal["start", "thinking", "delta", "tool_call", "done", "error"]


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    parameters_schema: dict[str, Any] = Field(default_factory=dict)


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: str | None = None


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ChatRole
    content: str = ""
    tool_name: str | None = None
    tool_calls: list[ToolCall] | None = None


class UsageStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    context_length: int = Field(default=4096, ge=256, le=131072)
    output_limit: int | None = Field(default=None, ge=1, le=32768)
    tools: list[ToolDefinition] | None = None
    response_mode: Literal["text", "json", "json_schema"] = "text"
    response_schema: dict[str, Any] | None = None
    keep_alive: str | None = None
    think: bool | None = None
    stop: list[str] | None = None
    request_id: str | None = None


class ChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    message: ChatMessage
    finish_reason: str | None = None
    usage: UsageStats = Field(default_factory=UsageStats)


class StreamEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: StreamEventKind
    text_delta: str | None = None
    tool_call: ToolCall | None = None
    finish_reason: str | None = None
    usage: UsageStats | None = None
    error_code: str | None = None
    error_message: str | None = None
    model: str | None = None


class EmbeddingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    inputs: list[str] = Field(min_length=1)
    request_id: str | None = None


class EmbeddingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    vectors: list[list[float]]


class ModelCapabilities(BaseModel):
    """Per-model capabilities.

    ``None`` means *unknown* — the provider did not tell us. This is
    different from ``False``, which means the provider explicitly says
    the capability is absent. Consumers must fall back when a value is
    ``None`` and refuse to claim support when it is ``False``.
    """

    model_config = ConfigDict(extra="forbid")

    text_generation: bool | None = None
    streaming: bool | None = None
    tool_calling: bool | None = None
    structured_output: bool | None = None
    vision: bool | None = None
    embeddings: bool | None = None
    reasoning: bool | None = None
    known_limitations: tuple[str, ...] = ()


class ModelMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    name: str
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    size_bytes: int | None = None
    modified_at: str | None = None
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)
    context_length: int | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class ProviderStatus:
    provider_id: str
    reachable: bool
    version: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)