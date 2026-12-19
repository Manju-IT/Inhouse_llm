"""High-level LLM service used by the API layer.

Responsibilities:

- Own the single :class:`httpx.AsyncClient` used by every provider.
- Expose provider status, model listing, chat, streaming, embeddings,
  cancellation and runtime information.
- Enforce per-provider concurrency (default 1, configurable via
  :meth:`reconfigure_concurrency`, which the application lifespan calls
  after reading ``provider_configs``).
- Resolve the default model when the caller does not provide one, using
  the discovered model list — never a hardcoded model name.
- Track ``last_known_status`` and ``last_discovery_at`` so the
  ``/api/v1/capabilities`` endpoint stays fast and truthful.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import AsyncIterator

import httpx

from ..config import Settings
from .concurrency import (
    CancellationRegistry,
    ProviderSemaphore,
    fit_to_context,
)
from .contracts import (
    ChatRequest,
    ChatResponse,
    EmbeddingRequest,
    EmbeddingResponse,
    ModelMetadata,
    ProviderStatus,
    StreamEvent,
)
from .errors import ProviderError, ProviderTimeoutError
from .ollama import OllamaProvider


logger = logging.getLogger(__name__)


class LLMManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._planner_cooldown = {}
        self._client: httpx.AsyncClient | None = None
        self._providers: dict[str, OllamaProvider] = {}
        self._semaphores: dict[str, ProviderSemaphore] = {}
        self._cancellation = CancellationRegistry()
        self._last_status: dict[str, ProviderStatus] = {}
        self._last_discovery_at: dict[str, datetime] = {}
        self._last_models: dict[str, list[ModelMetadata]] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        timeout = httpx.Timeout(
            self._settings.ollama_request_timeout_seconds,
            connect=5.0,
            read=self._settings.ollama_request_timeout_seconds,
        )
        self._client = httpx.AsyncClient(timeout=timeout, trust_env=False)

        ollama = OllamaProvider.from_settings(self._settings, client=self._client)
        self._providers[ollama.provider_id] = ollama
        self._semaphores[ollama.provider_id] = ProviderSemaphore(1)

        logger.info(
            "llm.started",
            extra={
                "provider": ollama.provider_id,
                "base_url": ollama.base_url,
            },
        )

    async def stop(self) -> None:
        client = self._client
        self._client = None
        self._providers.clear()
        self._semaphores.clear()
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - defensive
                logger.exception("llm.client.close_failed")
        logger.info("llm.stopped")

    async def reconfigure_concurrency(self, provider_id: str, limit: int) -> None:
        """Replace the semaphore for a provider with a new limit.

        Called by the application lifespan after reading
        ``provider_configs``. Safe at startup (no active requests). If
        called while requests are active, those continue under the old
        semaphore and new requests pick up the new one.
        """
        if provider_id not in self._providers:
            return
        normalized = max(1, int(limit))
        self._semaphores[provider_id] = ProviderSemaphore(normalized)
        logger.info(
            "llm.concurrency_reconfigured",
            extra={"provider": provider_id, "limit": normalized},
        )

    # ------------------------------------------------------------------
    # Provider inspection
    # ------------------------------------------------------------------

    def provider(self, provider_id: str = "ollama") -> OllamaProvider:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise ProviderError(
                f"Provider '{provider_id}' is not registered.",
                code="provider_not_registered",
            )
        return provider

    async def check_status(self, provider_id: str = "ollama") -> ProviderStatus:
        status = await self.provider(provider_id).check_availability()
        self._last_status[provider_id] = status
        return status

    def last_known_status(self, provider_id: str = "ollama") -> ProviderStatus | None:
        return self._last_status.get(provider_id)

    def last_models(self, provider_id: str = "ollama") -> list[ModelMetadata] | None:
        return self._last_models.get(provider_id)

    def last_discovery_at(self, provider_id: str = "ollama") -> datetime | None:
        return self._last_discovery_at.get(provider_id)

    # ------------------------------------------------------------------
    # Model discovery
    # ------------------------------------------------------------------

    async def list_models(
        self,
        *,
        provider_id: str = "ollama",
        refresh: bool = True,
    ) -> list[ModelMetadata]:
        if not refresh and provider_id in self._last_models:
            return self._last_models[provider_id]

        # Model metadata does not run inference. Do not wait behind a long chat.
        models = await self.provider(provider_id).list_models()

        self._last_models[provider_id] = models
        self._last_discovery_at[provider_id] = datetime.now(timezone.utc)
        self._last_status[provider_id] = ProviderStatus(
            provider_id=provider_id,
            reachable=True,
        )
        return models

    async def get_model(
        self, name: str, *, provider_id: str = "ollama"
    ) -> ModelMetadata | None:
        semaphore = self._semaphores[provider_id]
        async with semaphore.acquire():
            return await self.provider(provider_id).get_model(name)

    # ------------------------------------------------------------------
    # Model resolution
    # ------------------------------------------------------------------

    async def resolve_default_model(
        self,
        *,
        provider_id: str = "ollama",
        preferred: str | None = None,
        discovered_names: set[str] | None = None,
    ) -> str | None:
        """Pick a default model from the discovered list.

        Order of preference:

        1. ``preferred`` if it exists in the discovered set.
        2. ``Settings.default_model`` if it exists in the discovered set.
        3. The first discovered model advertising ``text_generation``.
        4. The first discovered model.
        5. ``None``.

        ``discovered_names`` allows callers that have already loaded the
        cache (e.g. the inference service) to avoid a network round-trip.
        """
        names = discovered_names
        if names is None:
            try:
                models = await self.list_models(provider_id=provider_id)
            except ProviderError:
                return None
            names = {m.name for m in models}
            ordered = [m.name for m in models]
            text_gen = [m.name for m in models if m.capabilities.text_generation is True]
        else:
            cached = self._last_models.get(provider_id) or []
            ordered = [m.name for m in cached if m.name in names]
            text_gen = [
                m.name
                for m in cached
                if m.name in names and m.capabilities.text_generation is True
            ]

        if preferred and preferred in names:
            return preferred
        settings_default = self._settings.default_model
        if settings_default and settings_default in names:
            return settings_default
        if text_gen:
            return text_gen[0]
        if ordered:
            return ordered[0]
        return None

    # ------------------------------------------------------------------
    # Chat
    # ------------------------------------------------------------------

    async def chat(
        self,
        request: ChatRequest,
        *,
        provider_id: str = "ollama",
        queue_timeout: float | None = None,
        progress=None,
    ) -> ChatResponse:
        semaphore = self._semaphores[provider_id]
        lease = semaphore.acquire()
        if progress:
            await progress("model_queue", f"Waiting for an inference slot for {request.model}.")
        try:
            # Do not use wait_for on __aenter__: a concurrent cancellation can
            # otherwise orphan an acquired semaphore lease.
            async with asyncio.timeout(queue_timeout):
                await lease.__aenter__()
        except TimeoutError as exc:
            raise ProviderTimeoutError("Local inference queue is busy; no chat request was sent.", code="inference_queue_busy") from exc
        try:
            if progress:
                await progress("model_request", f"Dispatching POST /api/chat for {request.model}.")
            provider = self.provider(provider_id)
            # Agent requests need live generation diagnostics. Ordinary chat
            # and other API clients retain their existing response behavior.
            if progress and request.response_mode in {"json", "json_schema"} and not request.tools:
                key = (provider_id, request.model)
                if self._planner_cooldown.get(key, 0) > time.monotonic():
                    raise ProviderError("Model temporarily cooling down after a runner failure. Direct tools remain available.", code="model_cooldown")
                request = request.model_copy(update={"context_length": self._settings.ollama_agent_context, "keep_alive": self._settings.ollama_agent_keep_alive})
                try:
                    result = await provider.chat_planner(request, progress=progress)
                except ProviderError as exc:
                    if exc.code in {"model_runner_failed", "planner_stream_timeout", "provider_timeout"}:
                        self._planner_cooldown[key] = time.monotonic() + 60
                    raise
                self._planner_cooldown.pop(key, None)
            else:
                result = await provider.chat(request)
            if progress:
                await progress("model_response", f"Ollama returned a response from {request.model}.")
            return result
        finally:
            await lease.__aexit__(None, None, None)

    async def stream_chat(
        self,
        request: ChatRequest,
        *,
        provider_id: str = "ollama",
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamEvent]:
        semaphore = self._semaphores[provider_id]
        request_id = request.request_id

        if request_id and cancel_event is None:
            cancel_event = self._cancellation.register(request_id)

        try:
            async with semaphore.acquire():
                async for event in self.provider(provider_id).stream_chat(
                    request, cancel_event=cancel_event
                ):
                    if cancel_event is not None and cancel_event.is_set():
                        yield StreamEvent(
                            kind="error",
                            error_code="cancelled",
                            error_message="The request was cancelled.",
                        )
                        return
                    yield event
        finally:
            if request_id:
                self._cancellation.unregister(request_id)

    def cancel(self, request_id: str) -> bool:
        return self._cancellation.cancel(request_id)

    # ------------------------------------------------------------------
    # Embeddings
    # ------------------------------------------------------------------

    async def embed(
        self,
        request: EmbeddingRequest,
        *,
        provider_id: str = "ollama",
    ) -> EmbeddingResponse:
        semaphore = self._semaphores[provider_id]
        async with semaphore.acquire():
            return await self.provider(provider_id).embed(request)

    # ------------------------------------------------------------------
    # Context budget helper
    # ------------------------------------------------------------------

    @staticmethod
    def fit_to_context(messages, context_length: int, output_limit: int):
        return fit_to_context(messages, context_length, output_limit)

    # ------------------------------------------------------------------
    # Runtime information
    # ------------------------------------------------------------------

    def runtime_info(self) -> dict:
        return {
            "active_inference": {
                provider_id: sem.active
                for provider_id, sem in self._semaphores.items()
            },
            "concurrency_limit": {
                provider_id: sem.limit
                for provider_id, sem in self._semaphores.items()
            },
            "pending_cancellations": self._cancellation.active_count(),
            "last_discovery_at": {
                provider_id: ts.isoformat()
                for provider_id, ts in self._last_discovery_at.items()
            },
        }