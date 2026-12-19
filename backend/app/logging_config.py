"""Structured logging configuration.

Emits one JSON object per log record on stdout. A per-request identifier
is propagated through :data:`request_id_var` so that all log lines within
a single HTTP request can be correlated.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from typing import Any


request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "personalos_request_id", default=None
)


_RESERVED_LOGRECORD_ATTRS = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        # OAuth redirect URLs may include one-time authorization codes/state.
        # Never print the query string on callback access logs.
        if record.name == "uvicorn.access":
            message = re.sub(r"(/api/v1/integrations/oauth/callback/[^?\s\x22]+)\?[^\s\x22]*", r"\1?[redacted]", message)
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            "request_id": request_id_var.get(),
        }

        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = record.stack_info

        for key, value in record.__dict__.items():
            if key in _RESERVED_LOGRECORD_ATTRS:
                continue
            if key.startswith("_"):
                continue
            try:
                json.dumps(value)
            except (TypeError, ValueError):
                payload[key] = repr(value)
            else:
                payload[key] = value

        return json.dumps(payload, ensure_ascii=False, default=repr)


def configure_logging(level: str = "INFO") -> None:
    """Install a JSON stdout handler on the root logger."""
    root = logging.getLogger()
    root.setLevel(level.upper())

    for existing in list(root.handlers):
        root.removeHandler(existing)

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)

    # Keep Uvicorn access/error logs but route them through the same handler.
    for noisy in ("uvicorn.access", "uvicorn.error", "uvicorn"):
        logging.getLogger(noisy).handlers = []
        logging.getLogger(noisy).propagate = True