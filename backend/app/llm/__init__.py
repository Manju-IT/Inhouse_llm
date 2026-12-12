"""Local model provider abstraction (Phase 2).

Contents:

- :mod:`.contracts`      Typed request/response/event contracts.
- :mod:`.errors`         Provider exception hierarchy.
- :mod:`.capabilities`   Model capability detection and defaults.
- :mod:`.structured`     Structured-output driver with bounded repair.
- :mod:`.concurrency`    Semaphore-per-provider, cancellation, context budget.
- :mod:`.ollama`         Concrete Ollama provider (HTTP client).
- :mod:`.manager`        High-level service used by the API layer.

The layer is *independent of the agent* and of persistence. It knows how
to talk to local inference providers and nothing else. Phase 3 wires it
into the agent orchestrator; the API layer wires it into inference and
model-management endpoints via :mod:`app.llm.manager`.
"""

from __future__ import annotations

from .contracts import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ChatRole,
    EmbeddingRequest,
    EmbeddingResponse,
    ModelCapabilities,
    ModelMetadata,
    ProviderStatus,
    StreamEvent,
    StreamEventKind,
    ToolCall,
    ToolDefinition,
    UsageStats,
)
from .errors import (
    ModelNotFoundError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StructuredOutputError,
)
from .manager import LLMManager


__all__ = [
    "ChatMessage",
    "ChatRequest",
    "ChatResponse",
    "ChatRole",
    "EmbeddingRequest",
    "EmbeddingResponse",
    "LLMManager",
    "ModelCapabilities",
    "ModelMetadata",
    "ModelNotFoundError",
    "ProviderError",
    "ProviderStatus",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "StreamEvent",
    "StreamEventKind",
    "StructuredOutputError",
    "ToolCall",
    "ToolDefinition",
    "UsageStats",
]