"""Read a supported document as structured sections."""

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
    max_chars: int = Field(default=200_000, ge=1_000, le=1_000_000)


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None
    text: str


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    document_kind: str
    extraction_status: str
    truncated: bool
    page_count: int | None = None
    sheet_count: int | None = None
    slide_count: int | None = None
    char_count: int
    word_count: int
    sections: list[_Section]
    error: str | None = None


class ReadDocumentTool(Tool):
    id = "documents.read"
    name = "Read document"
    description = (
        "Read a supported document (PDF, Word, Excel, PowerPoint, plain "
        "text, Markdown, CSV, JSON, XML, HTML) as a list of labelled "
        "sections. Prefers the index when it is fresh. Bounded by "
        "``max_chars``."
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
            result, resolved = await service.extract(
                arguments.path, max_chars=arguments.max_chars
            )
        except PathValidationError as exc:
            raise ToolPermanentError(exc.message, code=exc.code) from exc
        except ValidationAppError as exc:
            raise ToolPermanentError(str(exc), code=getattr(exc, "code", "invalid")) from exc

        return _Output(
            path=str(resolved),
            document_kind=result.document_kind,
            extraction_status=result.status.value,
            truncated=result.truncated,
            page_count=result.page_count,
            sheet_count=result.sheet_count,
            slide_count=result.slide_count,
            char_count=result.total_chars,
            word_count=result.total_words,
            sections=[
                _Section(location_label=s.location_label, text=s.text)
                for s in result.sections
            ],
            error=result.error_message,
        )