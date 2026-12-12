"""Read specific sections of a document by location hints."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...errors import ValidationAppError
from ...security.paths import PathValidationError
from ...tools.base import (
    SideEffectKind,
    Tool,
    ToolContext,
    ToolPermanentError,
)
from ..filesystem._helpers import path_scopes


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)
    location_hints: list[str] = Field(
        min_length=1,
        max_length=20,
        description=(
            "Location substrings to match against section labels, e.g. "
            '["page 3", "slide 2", "lines 100-150"].'
        ),
    )
    max_chars: int = Field(default=50_000, ge=1_000, le=500_000)


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None
    text: str


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    matched: list[_Section]
    matched_count: int
    available_labels: list[str]


class ReadDocumentSectionsTool(Tool):
    id = "documents.read_sections"
    name = "Read document sections"
    description = (
        "Read only the sections of a document whose location label matches "
        "any of the provided hints. Useful when the user asks for "
        '"page 5" or "lines 100-150" and the document is too large to '
        "read whole."
    )
    category = "documents"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _Input  # type: ignore[assignment]
    output_schema = _Output  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        return path_scopes(cls.id, cls.category, arguments)

    async def execute(  # type: ignore[override]
        self, arguments: _Input, context: ToolContext
    ) -> _Output:
        service = context.services.document_service
        if service is None:
            raise ToolPermanentError(
                "Document service is not available.", code="unavailable"
            )
        try:
            matched, resolved, result = await service.read_matching_sections(
                arguments.path,
                arguments.location_hints,
                max_chars=arguments.max_chars,
            )
        except PathValidationError as exc:
            raise ToolPermanentError(exc.message, code=exc.code) from exc
        except ValidationAppError as exc:
            raise ToolPermanentError(
                str(exc), code=getattr(exc, "code", "invalid")
            ) from exc

        return _Output(
            path=str(resolved),
            matched=[
                _Section(location_label=s.location_label, text=s.text)
                for s in matched
            ],
            matched_count=len(matched),
            available_labels=[
                s.location_label or ""
                for s in result.sections[:50]
                if s.location_label
            ],
        )