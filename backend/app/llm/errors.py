"""LLM provider exception hierarchy.

Every error raised by a provider maps to a stable ``code`` and is caught
by the API layer to produce the standard error envelope.
"""

from __future__ import annotations


class ProviderError(Exception):
    """Base class for all provider-side errors."""

    code = "provider_error"
    default_message = "The model provider reported an error."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict | None = None,
    ) -> None:
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details = details or {}


class ProviderUnavailableError(ProviderError):
    code = "provider_unavailable"
    default_message = "The model provider is not reachable."


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"
    default_message = "The model provider did not respond in time."


class ModelNotFoundError(ProviderError):
    code = "model_not_found"
    default_message = "The requested model is not installed."


class StructuredOutputError(ProviderError):
    code = "structured_output_failed"
    default_message = "The model did not produce a valid structured response."


class CancelledError(ProviderError):
    code = "cancelled"
    default_message = "The request was cancelled."