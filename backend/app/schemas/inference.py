"""Schemas for chat inference endpoints.

The wire contract is independent of :mod:`app.llm.contracts`. Streaming
events are serialized to SSE as::

    event: <kind>
    data: <json-encoded StreamEventOutput>

One SSE frame per event. The terminal events are ``done`` and ``error``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


ChatRole = Literal["system", "user", "assistant", "tool"]
ResponseMode = Literal["text", "json"]


class ChatMessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ChatRole
    content: str = Field(default="", max_length=100_000)


class ChatRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Empty or missing ``model`` → the resolver picks a model dynamically
    # from the discovered set. Do not invent a name.
    model: str | None = Field(default=None, max_length=200)
    messages: list[ChatMessageInput] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    context_length: int | None = Field(default=None, ge=256, le=131072)
    output_limit: int | None = Field(default=None, ge=1, le=32768)
    response_mode: ResponseMode = "text"
    # Client-side id used to correlate streamed responses and to issue a
    # cancellation via ``POST /api/v1/inference/cancel``. Required for
    # streaming; ignored for non-streaming requests.
    request_id: str | None = Field(default=None, max_length=64)
    # When set and the conversation exists, both the user message and the
    # assistant reply are persisted on success.
    conversation_id: int | None = None


class ChatUsageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None


class ChatResponseOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    message: ChatMessageInput
    finish_reason: str | None = None
    usage: ChatUsageOutput = Field(default_factory=ChatUsageOutput)


class StreamEventOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["start", "thinking", "delta", "tool_call", "done", "error"]
    text_delta: str | None = None
    tool_call: dict[str, Any] | None = None
    finish_reason: str | None = None
    usage: ChatUsageOutput | None = None
    error_code: str | None = None
    error_message: str | None = None
    model: str | None = None


class CancelRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=64)


class CancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cancelled: bool
    request_id: str