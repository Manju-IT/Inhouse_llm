"""URL tools.

- ``browser.open_url`` — open an HTTP(S) URL in the user's default browser.

Only ``http`` and ``https`` URLs are accepted. All other schemes
(``file:``, ``javascript:``, ``data:``, etc.) are rejected to prevent
the agent from being tricked into launching something the user did not
authorize.

The tool is scoped by hostname, so users can approve ``example.com``
without approving every URL.
"""

from __future__ import annotations

import webbrowser
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import (
    SideEffectKind,
    Tool,
    ToolContext,
    ToolPermanentError,
)


_ALLOWED_SCHEMES = frozenset({"http", "https"})


class OpenUrlOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    host: str
    opened: bool
    method: str


class OpenUrlTool(Tool):
    id = "browser.open_url"
    name = "Open URL in default browser"
    description = (
        "Open an HTTP or HTTPS URL in the user's default browser. Other "
        "schemes are rejected."
    )
    category = "browser"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 10.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

        url: str = Field(min_length=1, max_length=4000)

    output_schema = OpenUrlOutput  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        host = ""
        if arguments is not None and hasattr(arguments, "url"):
            try:
                host = urlparse(arguments.url).hostname or ""
            except Exception:
                host = ""
        if host:
            return [
                f"tool:{cls.id}:{host}",
                f"tool:{cls.id}",
                f"category:{cls.category}",
            ]
        return [f"tool:{cls.id}", f"category:{cls.category}"]

    async def execute(  # type: ignore[override]
        self, arguments: "OpenUrlTool.input_schema", context: ToolContext
    ) -> OpenUrlOutput:
        parsed = urlparse(arguments.url)
        if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
            raise ToolPermanentError(
                f"Only http and https URLs are permitted; got '{parsed.scheme}'.",
                code="unsupported_scheme",
            )
        if not parsed.hostname:
            raise ToolPermanentError(
                "The URL is missing a hostname.", code="missing_host"
            )

        try:
            opened = webbrowser.open(arguments.url, new=2, autoraise=True)
        except Exception as exc:
            raise ToolPermanentError(
                f"Failed to open the URL: {type(exc).__name__}",
                code="open_failed",
            ) from exc

        return OpenUrlOutput(
            url=arguments.url,
            host=parsed.hostname,
            opened=bool(opened),
            method="webbrowser.open",
        )