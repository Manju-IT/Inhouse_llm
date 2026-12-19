"""Concrete Ollama provider.

Implements the provider contract defined in :mod:`app.llm.contracts`
against a locally running Ollama HTTP service (default
``http://127.0.0.1:11434``). All HTTP calls go through a single
:class:`httpx.AsyncClient` owned by the manager.

Endpoints used:

- ``GET  /api/version``      — availability check
- ``GET  /api/tags``         — installed-model discovery
- ``POST /api/show``         — per-model metadata + capabilities
- ``POST /api/chat``         — chat (streaming or not)
- ``POST /api/embed``        — embeddings (optional)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, AsyncIterator

import httpx

from ..config import Settings
from .capabilities import (
    capabilities_from_ollama_show,
    parse_context_length_from_show,
)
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
    ToolCall,
    ToolDefinition,
    UsageStats,
)
from .errors import (
    CancelledError,
    ModelNotFoundError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


logger = logging.getLogger(__name__)


class OllamaProvider:
    """Provider implementation backed by Ollama's HTTP API."""

    provider_id = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        client: httpx.AsyncClient,
        timeout_seconds: float,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = client
        self._timeout = float(timeout_seconds)
        self.cpu_only = False
        self.agent_context = 2048
        self.agent_keep_alive = "30m"

    @classmethod
    def from_settings(
        cls, settings: Settings, *, client: httpx.AsyncClient
    ) -> "OllamaProvider":
        provider = cls(
            base_url=settings.ollama_base_url,
            client=client,
            timeout_seconds=settings.ollama_request_timeout_seconds,
        )
        provider.cpu_only = settings.ollama_cpu_only
        provider.agent_context = settings.ollama_agent_context
        provider.agent_keep_alive = settings.ollama_agent_keep_alive
        return provider

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    async def check_availability(self) -> ProviderStatus:
        try:
            response = await self._client.get(
                f"{self.base_url}/api/version",
                timeout=httpx.Timeout(3.0, connect=2.0),
            )
        except httpx.ConnectError as exc:
            return ProviderStatus(
                provider_id=self.provider_id,
                reachable=False,
                error_code="connection_refused",
                error_message="Ollama is not accepting connections.",
                extra={"hint": str(exc)[:200]},
            )
        except httpx.TimeoutException:
            return ProviderStatus(
                provider_id=self.provider_id,
                reachable=False,
                error_code="timeout",
                error_message="Ollama did not respond to version check.",
            )

        if response.status_code >= 400:
            return ProviderStatus(
                provider_id=self.provider_id,
                reachable=False,
                error_code=f"http_{response.status_code}",
                error_message=response.text[:200] or "Unexpected response.",
            )

        try:
            body = response.json()
        except ValueError:
            return ProviderStatus(
                provider_id=self.provider_id,
                reachable=False,
                error_code="invalid_response",
                error_message="Ollama returned a non-JSON response.",
            )

        return ProviderStatus(
            provider_id=self.provider_id,
            reachable=True,
            version=body.get("version"),
        )

    # ------------------------------------------------------------------
    # Model listing / metadata
    # ------------------------------------------------------------------

    async def list_models(self) -> list[ModelMetadata]:
        try:
            response = await self._client.get(
                f"{self.base_url}/api/tags",
                timeout=self._timeout,
            )
        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                "Ollama is not accepting connections.",
                details={"hint": str(exc)[:200]},
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Ollama timed out while listing models."
            ) from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"Ollama returned HTTP {response.status_code}.",
                code=f"http_{response.status_code}",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "Ollama returned a non-JSON model list.",
                code="invalid_response",
            ) from exc

        models: list[ModelMetadata] = []
        for entry in payload.get("models", []) or []:
            name = entry.get("name") or entry.get("model")
            if not name:
                continue
            details = entry.get("details") or {}
            models.append(
                ModelMetadata(
                    provider_id=self.provider_id,
                    name=name,
                    family=details.get("family"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                    size_bytes=entry.get("size"),
                    modified_at=entry.get("modified_at"),
                    capabilities=ModelCapabilities(),  # populated below
                )
            )

        # Enrich with per-model metadata (capabilities, context length).
        # Ollama's ``/api/tags`` payload does not include capabilities.
        for model in models:
            try:
                show = await self._show(name=model.name)
            except ProviderError as exc:
                logger.warning(
                    "ollama.show.failed",
                    extra={"model": model.name, "error": exc.message},
                )
                continue
            model.capabilities = capabilities_from_ollama_show(show)
            model.context_length = parse_context_length_from_show(show)
            model.raw_metadata = {
                "family": (show.get("details") or {}).get("family"),
                "parameter_size": (show.get("details") or {}).get(
                    "parameter_size"
                ),
                "quantization_level": (show.get("details") or {}).get(
                    "quantization_level"
                ),
                "capabilities": show.get("capabilities") or [],
            }
            if model.family is None:
                model.family = (show.get("details") or {}).get("family")
            if model.parameter_size is None:
                model.parameter_size = (show.get("details") or {}).get(
                    "parameter_size"
                )
            if model.quantization is None:
                model.quantization = (show.get("details") or {}).get(
                    "quantization_level"
                )

        return models

    async def get_model(self, name: str) -> ModelMetadata | None:
        try:
            show = await self._show(name=name)
        except ModelNotFoundError:
            return None

        details = show.get("details") or {}
        metadata = ModelMetadata(
            provider_id=self.provider_id,
            name=name,
            family=details.get("family"),
            parameter_size=details.get("parameter_size"),
            quantization=details.get("quantization_level"),
            capabilities=capabilities_from_ollama_show(show),
            context_length=parse_context_length_from_show(show),
            raw_metadata={
                "capabilities": show.get("capabilities") or [],
            },
        )
        return metadata

    async def _show(self, *, name: str) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self.base_url}/api/show",
                json={"model": name},
                timeout=self._timeout,
            )
        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                "Ollama is not accepting connections."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama timed out on /api/show.") from exc

        if response.status_code == 404:
            raise ModelNotFoundError(f"Model not found: {name}")
        if response.status_code >= 400:
            raise ProviderError(
                f"Ollama returned HTTP {response.status_code} on /api/show.",
                code=f"http_{response.status_code}",
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(
                "Ollama returned a non-JSON show response.",
                code="invalid_response",
            ) from exc

    # ------------------------------------------------------------------
    # Chat (non-streaming)
    # ------------------------------------------------------------------

    async def chat(self, request: ChatRequest) -> ChatResponse:
        body = self._build_chat_body(request, stream=False)
        started = time.monotonic()
        logger.info("ollama.chat.request_start model=%s num_ctx=%s num_predict=%s", request.model, request.context_length, request.output_limit)
        try:
            response = await self._client.post(
                f"{self.base_url}/api/chat",
                json=body,
                timeout=self._timeout,
            )
        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                "Ollama is not accepting connections."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Ollama timed out during chat generation."
            ) from exc

        logger.info("ollama.chat.response model=%s status=%s elapsed_ms=%.0f", request.model, response.status_code, (time.monotonic()-started)*1000)
        if response.status_code == 404:
            raise ModelNotFoundError(f"Model not found: {request.model}")
        if response.status_code >= 400:
            text = response.text
            logger.error("Ollama chat HTTP %s: %s", response.status_code, text[:300])
            if "out of memory" in text.lower() or "oom" in text.lower():
                raise ProviderError(
                    "The model does not fit in available RAM.",
                    code="out_of_memory",
                )
            if "forcibly closed" in text.lower() or "runner" in text.lower() or "connection reset" in text.lower():
                raise ProviderError("Ollama accepted the request but its model runner failed. Inspect the Ollama server log.", code="model_runner_failed")
            raise ProviderError(
                f"Ollama returned HTTP {response.status_code}.",
                code=f"http_{response.status_code}",
                details={"body": text[:300]},
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "Ollama returned a non-JSON chat response.",
                code="invalid_response",
            ) from exc

        return self._parse_chat_response(payload, request.model)

    # ------------------------------------------------------------------
    # Chat (streaming)
    # ------------------------------------------------------------------

    async def chat_planner(self, request: ChatRequest, *, progress=None) -> ChatResponse:
        """Collect a complete streamed decision and report non-sensitive timing.

        An HTTP read timeout now measures absence of stream data, not the
        duration of the entire completion. The orchestrator still enforces
        an independent wall-clock planning/task budget.
        """
        from contextlib import aclosing

        started = time.monotonic()
        last_progress = started
        received_headers = False
        first_token = False
        answer_chars = 0
        parts = []
        logger.info("ollama.planner.start model=%s num_ctx=%s num_predict=%s prompt_chars=%s",
            request.model, request.context_length, request.output_limit,
            sum(len(message.content) for message in request.messages))

        async def report(stage, message):
            if progress:
                await progress(stage, message)

        try:
            async with aclosing(self.stream_chat(request)) as stream:
                async for event in stream:
                    now = time.monotonic()
                    if event.kind == "start":
                        received_headers = True
                        await report("model_wait_token", "Ollama opened the response stream; waiting for model output.")
                    elif event.kind in ("delta", "thinking"):
                        if not first_token:
                            first_token = True
                            last_progress = now
                            await report("model_generating", f"Ollama began generating after {now-started:.1f}s. Waiting for a complete validated decision.")
                        if event.kind == "delta" and event.text_delta:
                            answer_chars += len(event.text_delta)
                            if answer_chars > 16000:
                                raise ProviderError("Planner produced an oversized response. No tool was executed.", code="planner_output_limit")
                            parts.append(event.text_delta)
                        if now-last_progress >= 5:
                            last_progress = now
                            await report("model_generating", f"Local model is generating ({now-started:.0f}s elapsed); no tool has executed.")
                    elif event.kind == "error":
                        raise ProviderError(event.error_message or "Ollama stream reported an error.", code=event.error_code or "provider_error")
                    elif event.kind == "done":
                        text = "".join(parts)
                        if not text.strip():
                            raise ProviderError("Ollama finished without producing a usable planner answer. No tool was executed.", code="empty_planner_answer")
                        usage = event.usage or UsageStats()
                        logger.info("ollama.planner.complete model=%s elapsed_ms=%.0f load_ms=%s prompt_tokens=%s output_tokens=%s finish=%s",
                            request.model, (now-started)*1000, usage.load_duration_ms, usage.prompt_tokens, usage.completion_tokens, event.finish_reason)
                        await report("model_decision_ready", f"Complete response received in {now-started:.1f}s; validating tool arguments.")
                        return ChatResponse(model=event.model or request.model,
                            message=ChatMessage(role="assistant", content=text),
                            finish_reason=event.finish_reason, usage=usage)
        except ProviderTimeoutError as exc:
            stage = "after output began" if first_token else ("before the first generated token" if received_headers else "before response headers")
            raise ProviderTimeoutError(f"Ollama stopped responding {stage} ({time.monotonic()-started:.1f}s elapsed). No tool was executed from this model request.",
                code="planner_stream_timeout", details={"received_headers": received_headers, "received_tokens": first_token}) from exc
        except httpx.TransportError as exc:
            raise ProviderError(f"Ollama connection failed during planning ({type(exc).__name__}). Check its server log.", code="model_runner_failed") from exc
        raise ProviderError("Ollama stream ended without a completion event. No partial model output was executed.", code="incomplete_model_response")

    async def stream_chat(
        self,
        request: ChatRequest,
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamEvent]:
        body = self._build_chat_body(request, stream=True)
        url = f"{self.base_url}/api/chat"

        try:
            async with self._client.stream(
                "POST",
                url,
                json=body,
                timeout=self._timeout,
            ) as response:
                if response.status_code == 404:
                    raise ModelNotFoundError(f"Model not found: {request.model}")
                if response.status_code >= 400:
                    text = await response.aread()
                    decoded = text.decode("utf-8", errors="replace")
                    logger.error("Ollama streaming chat HTTP %s: %s", response.status_code, decoded[:300])
                    if "out of memory" in decoded.lower():
                        raise ProviderError(
                            "The model does not fit in available RAM.",
                            code="out_of_memory",
                        )
                    if any(marker in decoded.lower() for marker in ("forcibly closed", "runner", "connection reset")):
                        raise ProviderError("Ollama accepted the request but its model runner failed. Inspect the Ollama server log.", code="model_runner_failed")
                    raise ProviderError(
                        f"Ollama returned HTTP {response.status_code}.",
                        code=f"http_{response.status_code}",
                        details={"body": decoded[:300]},
                    )

                yield StreamEvent(kind="start", model=request.model)

                started_at = time.monotonic()
                accumulated_usage = UsageStats()
                final_message: ChatMessage | None = None

                async for line in response.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        raise CancelledError("The request was cancelled.")
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        logger.warning(
                            "ollama.stream.bad_chunk",
                            extra={"preview": line[:120]},
                        )
                        continue

                    if "error" in chunk and chunk["error"]:
                        yield StreamEvent(
                            kind="error",
                            error_code="provider_error",
                            error_message=str(chunk["error"])[:300],
                        )
                        return

                    message = chunk.get("message") or {}
                    content_delta = message.get("content") or ""
                    thinking_delta = message.get("thinking") or ""
                    tool_calls = message.get("tool_calls") or []

                    if thinking_delta:
                        yield StreamEvent(kind="thinking", text_delta=thinking_delta)
                    if content_delta:
                        yield StreamEvent(kind="delta", text_delta=content_delta)

                    for raw_call in tool_calls:
                        function = raw_call.get("function") or {}
                        name = function.get("name")
                        arguments = function.get("arguments")
                        if not name:
                            continue
                        if isinstance(arguments, str):
                            try:
                                arguments = json.loads(arguments)
                            except json.JSONDecodeError:
                                arguments = {}
                        if not isinstance(arguments, dict):
                            arguments = {}
                        yield StreamEvent(
                            kind="tool_call",
                            tool_call=ToolCall(
                                name=name,
                                arguments=arguments,
                                call_id=raw_call.get("id"),
                            ),
                        )

                    if chunk.get("done"):
                        accumulated_usage = UsageStats(
                            prompt_tokens=chunk.get("prompt_eval_count"),
                            completion_tokens=chunk.get("eval_count"),
                            total_tokens=(
                                (chunk.get("prompt_eval_count") or 0)
                                + (chunk.get("eval_count") or 0)
                                or None
                            ),
                            total_duration_ms=(
                                float(chunk.get("total_duration", 0)) / 1_000_000
                                if chunk.get("total_duration")
                                else None
                            ),
                            load_duration_ms=(
                                float(chunk.get("load_duration", 0)) / 1_000_000
                                if chunk.get("load_duration")
                                else None
                            ),
                        )
                        final_message = ChatMessage(
                            role="assistant",
                            content="",  # filled in by the caller
                        )
                        _ = final_message
                        yield StreamEvent(
                            kind="done",
                            finish_reason=chunk.get("done_reason") or "stop",
                            usage=accumulated_usage,
                            model=request.model,
                        )
                        return

        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                "Ollama is not accepting connections."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Ollama timed out during streaming."
            ) from exc

    # ------------------------------------------------------------------
    # Embeddings
    # ------------------------------------------------------------------

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        try:
            response = await self._client.post(
                f"{self.base_url}/api/embed",
                json={"model": request.model, "input": request.inputs},
                timeout=self._timeout,
            )
        except httpx.ConnectError as exc:
            raise ProviderUnavailableError(
                "Ollama is not accepting connections."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama timed out on /api/embed.") from exc

        if response.status_code == 404:
            raise ModelNotFoundError(f"Model not found: {request.model}")
        if response.status_code >= 400:
            raise ProviderError(
                f"Ollama returned HTTP {response.status_code} on /api/embed.",
                code=f"http_{response.status_code}",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "Ollama returned a non-JSON embedding response.",
                code="invalid_response",
            ) from exc

        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list):
            raise ProviderError(
                "Ollama's /api/embed response is missing 'embeddings'.",
                code="invalid_response",
            )
        vectors = [list(map(float, vec)) for vec in embeddings]
        return EmbeddingResponse(model=request.model, vectors=vectors)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _build_chat_body(self, request: ChatRequest, *, stream: bool) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        for message in request.messages:
            entry: dict[str, Any] = {
                "role": message.role,
                "content": message.content,
            }
            if message.tool_name:
                entry["tool_name"] = message.tool_name
            if message.tool_calls:
                entry["tool_calls"] = [
                    {
                        "function": {
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                    }
                    for call in message.tool_calls
                ]
            messages.append(entry)

        options: dict[str, Any] = {
            "temperature": request.temperature,
            "num_ctx": request.context_length,
        }
        if self.cpu_only:
            options["num_gpu"] = 0
        if request.output_limit is not None:
            options["num_predict"] = request.output_limit
        if request.stop:
            options["stop"] = list(request.stop)

        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "stream": stream,
            "options": options,
        }
        if request.keep_alive:
            body["keep_alive"] = request.keep_alive
        if request.think is not None:
            body["think"] = request.think
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters_schema or {"type": "object"},
                    },
                }
                for tool in request.tools
            ]

        if request.response_mode == "json_schema" and request.response_schema:
            body["format"] = request.response_schema
        elif request.response_mode == "json":
            body["format"] = "json"

        return body

    def _parse_chat_response(
        self, payload: dict[str, Any], model: str
    ) -> ChatResponse:
        message = payload.get("message") or {}
        role: ChatRole = message.get("role") or "assistant"
        content = message.get("content") or ""

        tool_calls: list[ToolCall] = []
        raw_calls = message.get("tool_calls") or []
        for raw in raw_calls:
            function = raw.get("function") or {}
            name = function.get("name")
            if not name:
                continue
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            tool_calls.append(
                ToolCall(
                    name=name,
                    arguments=arguments,
                    call_id=raw.get("id") or uuid.uuid4().hex,
                )
            )

        usage = UsageStats(
            prompt_tokens=payload.get("prompt_eval_count"),
            completion_tokens=payload.get("eval_count"),
            total_tokens=(
                (payload.get("prompt_eval_count") or 0)
                + (payload.get("eval_count") or 0)
                or None
            ),
            total_duration_ms=(
                float(payload.get("total_duration", 0)) / 1_000_000
                if payload.get("total_duration")
                else None
            ),
            load_duration_ms=(
                float(payload.get("load_duration", 0)) / 1_000_000
                if payload.get("load_duration")
                else None
            ),
        )

        return ChatResponse(
            model=payload.get("model") or model,
            message=ChatMessage(
                role=role,
                content=content,
                tool_calls=tool_calls or None,
            ),
            finish_reason=payload.get("done_reason") or "stop",
            usage=usage,
        )