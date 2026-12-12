"""Application-wide error types and FastAPI exception handlers.

Every error response shares the same JSON envelope::

    {
      "error": {
        "code": "<machine-readable-code>",
        "message": "<human-readable-message>",
        "request_id": "<optional-request-id>",
        "details": { ... }
      }
    }

Handlers are registered by :func:`register_exception_handlers` and wire
:class:`AppError`, :class:`RequestValidationError`, and Starlette's
``HTTPException`` into this envelope. Unhandled exceptions are logged and
reported as a generic 500 so that no internal detail leaks to the client.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logging_config import request_id_var


logger = logging.getLogger(__name__)


def _current_request_id() -> str | None:
    return request_id_var.get()


def _error_payload(
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": _current_request_id(),
            "details": details or {},
        }
    }


class AppError(Exception):
    """Base class for explicitly raised, structured application errors."""

    code: str = "app_error"
    http_status: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        self.code = code or self.code
        self.details = details or {}
        if http_status is not None:
            self.http_status = http_status


class NotFoundError(AppError):
    code = "not_found"
    http_status = status.HTTP_404_NOT_FOUND
    default_message = "The requested resource was not found."


class ValidationAppError(AppError):
    code = "validation_error"
    http_status = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_message = "The request was invalid."


class ForbiddenError(AppError):
    code = "forbidden"
    http_status = status.HTTP_403_FORBIDDEN
    default_message = "This operation is not permitted."


class ConflictError(AppError):
    code = "conflict"
    http_status = status.HTTP_409_CONFLICT
    default_message = "The request conflicts with the current state."


class UnavailableError(AppError):
    code = "unavailable"
    http_status = status.HTTP_503_SERVICE_UNAVAILABLE
    default_message = "The required service is not available."


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the given application."""

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "app.error",
            extra={"code": exc.code, "details": exc.details},
        )
        return JSONResponse(
            status_code=exc.http_status,
            content=_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_error_payload(
                code="validation_error",
                message="Request validation failed.",
                details={"errors": exc.errors()},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                code=f"http_{exc.status_code}",
                message=str(exc.detail),
            ),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("unhandled.exception")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload(
                code="internal_error",
                message="An unexpected error occurred.",
            ),
        )