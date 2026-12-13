"""Open the original source of an integration item."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...integrations.errors import IntegrationError
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    map_integration_error,
    require_registry,
    resolve_account,
)


class _OpenOriginalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    item_id: str = Field(min_length=1, max_length=1000)
    account_id: int | None = None


class _OpenOriginalOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    item_id: str
    url: str
    note: str


class OpenOriginalTool(Tool):
    id = "integrations.open_original"
    name = "Get the original source link"
    description = (
        "Return the URL a user can open to see the original email, Drive "
        "file, or calendar event in the provider's web UI. This tool does "
        "not open the URL itself — the user (or another tool like "
        "``browser.open_url``) decides whether to open it."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 20.0
    input_schema = _OpenOriginalInput  # type: ignore[assignment]
    output_schema = _OpenOriginalOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _OpenOriginalInput, context: ToolContext
    ) -> _OpenOriginalOutput:
        registry = require_registry(context)
        provider = registry.require(arguments.provider)
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session,
                provider=arguments.provider,
                account_id=arguments.account_id,
            )
            try:
                url = await provider.open_url(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _OpenOriginalOutput(
            provider=arguments.provider,
            item_id=arguments.item_id,
            url=url,
            note=(
                "This is the URL of the original item. Use browser.open_url "
                "if you want PersonalOS to open it in the user's system "
                "browser."
            ),
        )