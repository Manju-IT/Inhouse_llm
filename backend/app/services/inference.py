"""Inference service.

Orchestrates the pieces required for a chat request:

1. Resolve a model (input override → user preference → dynamic discovery).
2. Merge generation parameters (request → model preferences → user
   settings → hard defaults).
3. Apply the context-budget fitter.
4. Persist the user message when a conversation is supplied.
5. Dispatch to the manager (non-streaming or streaming).
6. Persist the assistant message on success.

No model name is ever invented: when no usable model is available the
service raises :class:`UnavailableError` with a clear, actionable message.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..database.models import Conversation
from ..database.repositories import (
    ConversationRepository,
    ModelRepository,
    SettingsRepository,
)
from ..database.enums import MessageRole
from ..errors import NotFoundError, UnavailableError, ValidationAppError
from ..llm.contracts import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    StreamEvent,
)
from ..llm.errors import ProviderError
from ..llm.manager import LLMManager
from ..schemas.inference import (
    ChatMessageInput,
    ChatRequestInput,
    ChatResponseOutput,
    ChatUsageOutput,
    StreamEventOutput,
)
from ..services.conversations import ConversationService


logger = logging.getLogger(__name__)


_DEFAULT_PROVIDER = "ollama"
_DEFAULT_TEMPERATURE = 0.7
_DEFAULT_CONTEXT = 4096


@dataclass
class PreparedRequest:
    request: ChatRequest
    conversation: Conversation | None
    request_id: str
    system_prompt: str | None


def _to_chat_usage(usage) -> ChatUsageOutput:
    return ChatUsageOutput(
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
        total_duration_ms=usage.total_duration_ms,
        load_duration_ms=usage.load_duration_ms,
    )


def _to_chat_message(message) -> ChatMessageInput:
    return ChatMessageInput(role=message.role, content=message.content)


def _to_stream_output(event: StreamEvent) -> StreamEventOutput:
    tool_call = None
    if event.tool_call is not None:
        tool_call = {
            "name": event.tool_call.name,
            "arguments": event.tool_call.arguments,
            "call_id": event.tool_call.call_id,
        }
    return StreamEventOutput(
        kind=event.kind,
        text_delta=event.text_delta,
        tool_call=tool_call,
        finish_reason=event.finish_reason,
        usage=_to_chat_usage(event.usage) if event.usage is not None else None,
        error_code=event.error_code,
        error_message=event.error_message,
        model=event.model,
    )


class InferenceService:
    def __init__(
        self,
        session: AsyncSession,
        manager: LLMManager,
        settings: Settings,
    ) -> None:
        self.session = session
        self.manager = manager
        self.settings = settings
        self.model_repo = ModelRepository(session)
        self.settings_repo = SettingsRepository(session)
        self.conversation_repo = ConversationRepository(session)
        self.conversations = ConversationService(session)

    # ------------------------------------------------------------------
    # Preparation
    # ------------------------------------------------------------------

    async def prepare(
        self,
        payload: ChatRequestInput,
        provider_id: str = _DEFAULT_PROVIDER,
    ) -> PreparedRequest:
        conversation = await self._validate_conversation(payload)
        resolved_model = await self._resolve_model(payload.model, provider_id)
        meta = await self.model_repo.get_discovered(provider_id, resolved_model)
        prefs = await self.model_repo.get_preferences(provider_id)
        user_settings = await self._load_user_settings()

        temperature = _first_not_none(
            payload.temperature,
            prefs.temperature if prefs else None,
            user_settings.get("temperature"),
            _DEFAULT_TEMPERATURE,
        )
        context_length = _first_not_none(
            payload.context_length,
            prefs.context_length if prefs else None,
            meta.context_length if meta else None,
            user_settings.get("context_length"),
            _DEFAULT_CONTEXT,
        )
        output_limit = _first_not_none(
            payload.output_limit,
            prefs.output_limit if prefs else None,
            _default_output_limit(context_length),
        )
        keep_alive = prefs.keep_alive if prefs else None
        request_id = payload.request_id or uuid.uuid4().hex

        chat_messages = [
            ChatMessage(role=m.role, content=m.content) for m in payload.messages
        ]
        fit_messages, dropped = self.manager.fit_to_context(
            chat_messages, context_length, output_limit
        )
        if dropped:
            logger.info(
                "inference.context_truncated",
                extra={"dropped_messages": dropped, "context_length": context_length},
            )

        request = ChatRequest(
            model=resolved_model,
            messages=fit_messages,
            temperature=float(temperature),
            context_length=int(context_length),
            output_limit=int(output_limit),
            response_mode="json" if payload.response_mode == "json" else "text",
            keep_alive=keep_alive,
            request_id=request_id,
        )

        if conversation is not None and payload.messages:
            last_user = next(
                (m for m in reversed(payload.messages) if m.role == "user"),
                None,
            )
            if last_user is not None:
                await self.conversations.add_message(
                    conversation,
                    role=MessageRole.USER,
                    content=last_user.content,
                )
                await self.session.commit()

        return PreparedRequest(
            request=request,
            conversation=conversation,
            request_id=request_id,
            system_prompt=None,
        )

    # ------------------------------------------------------------------
    # Non-streaming
    # ------------------------------------------------------------------

    async def chat(self, prepared: PreparedRequest) -> ChatResponseOutput:
        try:
            response: ChatResponse = await self.manager.chat(prepared.request)
        except ProviderError as exc:
            raise _map_provider_error(exc) from exc

        if prepared.conversation is not None:
            await self.conversations.add_message(
                prepared.conversation,
                role=MessageRole.ASSISTANT,
                content=response.message.content,
            )
            await self.session.commit()

        return ChatResponseOutput(
            model=response.model,
            message=_to_chat_message(response.message),
            finish_reason=response.finish_reason,
            usage=_to_chat_usage(response.usage),
        )

    # ------------------------------------------------------------------
    # Streaming
    # ------------------------------------------------------------------

    async def stream(
        self, prepared: PreparedRequest
    ) -> AsyncIterator[StreamEventOutput]:
        accumulated: list[str] = []
        finish_reason: str | None = None
        saw_error = False

        try:
            async for event in self.manager.stream_chat(prepared.request):
                if event.kind == "delta" and event.text_delta:
                    accumulated.append(event.text_delta)
                if event.kind == "done":
                    finish_reason = event.finish_reason or "stop"
                if event.kind == "error":
                    saw_error = True
                yield _to_stream_output(event)

            if not saw_error and prepared.conversation is not None:
                await self.conversations.add_message(
                    prepared.conversation,
                    role=MessageRole.ASSISTANT,
                    content="".join(accumulated),
                )
                await self.session.commit()

        except ProviderError as exc:
            logger.warning(
                "inference.stream.provider_error",
                extra={"code": exc.code, "message": exc.message},
            )
            yield StreamEventOutput(
                kind="error",
                error_code=exc.code,
                error_message=exc.message,
                model=prepared.request.model,
            )
        except Exception:  # pragma: no cover - defensive
            logger.exception("inference.stream.unexpected_error")
            yield StreamEventOutput(
                kind="error",
                error_code="internal_error",
                error_message="An unexpected error occurred during streaming.",
                model=prepared.request.model,
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _validate_conversation(
        self, payload: ChatRequestInput
    ) -> Conversation | None:
        if payload.conversation_id is None:
            return None
        conversation = await self.conversation_repo.get_active(payload.conversation_id)
        if conversation is None:
            raise NotFoundError(
                f"Conversation not found: {payload.conversation_id}"
            )
        return conversation

    async def _resolve_model(
        self, requested: str | None, provider_id: str
    ) -> str:
        discovered = await self.model_repo.list_discovered(provider_id)
        discovered_names = {row.name for row in discovered}

        prefs = await self.model_repo.get_preferences(provider_id)
        preferred = requested or (prefs.chat_model if prefs else None)

        if requested and requested not in discovered_names:
            # Try a fresh refresh before failing — user may have just pulled it.
            try:
                live = await self.manager.list_models(
                    provider_id=provider_id, refresh=True
                )
                await self.model_repo.replace_discovered(
                    provider_id,
                    [m.model_dump(mode="python") for m in live],
                )
                await self.session.commit()
                discovered_names = {m.name for m in live}
            except ProviderError as exc:
                raise UnavailableError(
                    "Cannot verify the requested model: provider is not reachable.",
                    details={"code": exc.code},
                ) from exc
            if requested not in discovered_names:
                raise NotFoundError(f"Model not installed: {requested}")

        if preferred and preferred in discovered_names:
            return preferred

        resolved = await self.manager.resolve_default_model(
            provider_id=provider_id,
            preferred=requested,
            discovered_names=discovered_names,
        )
        if resolved is None:
            raise UnavailableError(
                "No usable chat model is available. Install a text-generation "
                "model in Ollama and try again.",
                details={"discovered_count": len(discovered_names)},
            )
        return resolved

    async def _load_user_settings(self) -> dict:
        try:
            return await self.settings_repo.list_values()
        except Exception:  # pragma: no cover - defensive
            logger.exception("inference.load_user_settings_failed")
            return {}


def _first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None


def _default_output_limit(context_length: int) -> int:
    """Reserve roughly a quarter of the context for the completion."""
    return max(256, context_length // 4)


def _map_provider_error(exc: ProviderError) -> Exception:
    from ..llm.errors import ModelNotFoundError, ProviderUnavailableError, ProviderTimeoutError

    if isinstance(exc, ModelNotFoundError):
        return NotFoundError(exc.message, details={"code": exc.code})
    if isinstance(exc, (ProviderUnavailableError, ProviderTimeoutError)):
        return UnavailableError(exc.message, details={"code": exc.code})
    return ValidationAppError(exc.message, details={"code": exc.code})