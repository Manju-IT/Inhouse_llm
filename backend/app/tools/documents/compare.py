"""Compare two documents."""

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


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path_a: str = Field(min_length=1, max_length=4000)
    path_b: str = Field(min_length=1, max_length=4000)
    max_chars: int = Field(default=100_000, ge=1_000, le=500_000)


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path_a: str
    path_b: str
    length_a: int
    length_b: int
    similarity: float
    common_prefix_chars: int
    common_suffix_chars: int
    sample_diffs: list[str]


class CompareDocumentsTool(Tool):
    id = "documents.compare"
    name = "Compare two documents"
    description = (
        "Compare the extracted text of two documents. Returns a similarity "
        "ratio (0–1) and a small set of sample differences. Best for "
        "documents under ~100k characters; large documents are truncated."
    )
    category = "documents"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _Input  # type: ignore[assignment]
    output_schema = _Output  # type: ignore[assignment]

    @classmethod
    def scope_candidates(cls, arguments: BaseModel | None) -> list[str]:
        base = [f"tool:{cls.id}", f"category:{cls.category}"]
        if arguments is not None:
            a = getattr(arguments, "path_a", None)
            b = getattr(arguments, "path_b", None)
            extra: list[str] = []
            for p in (a, b):
                if not p:
                    continue
                try:
                    from pathlib import Path

                    resolved = str(Path(p).expanduser().resolve())
                except OSError:
                    resolved = ""
                if resolved:
                    extra.append(f"tool:{cls.id}:{resolved}")
            return extra + base
        return base

    async def execute(  # type: ignore[override]
        self, arguments: _Input, context: ToolContext
    ) -> _Output:
        service = context.services.document_service
        if service is None:
            raise ToolPermanentError(
                "Document service is not available.", code="unavailable"
            )
        try:
            cmp = await service.compare(
                arguments.path_a, arguments.path_b, max_chars=arguments.max_chars
            )
        except PathValidationError as exc:
            raise ToolPermanentError(exc.message, code=exc.code) from exc
        except ValidationAppError as exc:
            raise ToolPermanentError(
                str(exc), code=getattr(exc, "code", "invalid")
            ) from exc

        return _Output(
            path_a=cmp.path_a,
            path_b=cmp.path_b,
            length_a=cmp.length_a,
            length_b=cmp.length_b,
            similarity=cmp.similarity,
            common_prefix_chars=cmp.common_prefix_chars,
            common_suffix_chars=cmp.common_suffix_chars,
            sample_diffs=cmp.sample_diffs,
        )