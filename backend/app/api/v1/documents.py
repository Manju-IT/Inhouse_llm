"""Document read and compare endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from ..deps import get_document_service
from ...errors import ValidationAppError
from ...schemas.filesystem import DocumentRead, DocumentSectionRead
from ...security.paths import PathValidationError
from ...services.document_service import DocumentService


router = APIRouter(prefix="/documents")


class ReadDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)
    max_chars: int = Field(default=200_000, ge=1_000, le=1_000_000)


@router.post(
    "/read",
    response_model=DocumentRead,
    summary="Read a supported document",
)
async def read_document(
    payload: ReadDocumentRequest,
    service: DocumentService = Depends(get_document_service),
) -> DocumentRead:
    try:
        result, resolved = await service.extract(
            payload.path, max_chars=payload.max_chars
        )
    except PathValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message,
        ) from exc
    except ValidationAppError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc),
        ) from exc
    return DocumentRead(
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
            DocumentSectionRead(
                location_label=s.location_label,
                text=s.text,
                char_start=s.char_start,
                char_end=s.char_end,
            )
            for s in result.sections
        ],
        error=result.error_message,
    )


class CompareDocumentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path_a: str = Field(min_length=1, max_length=4000)
    path_b: str = Field(min_length=1, max_length=4000)
    max_chars: int = Field(default=100_000, ge=1_000, le=500_000)


class CompareDocumentsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path_a: str
    path_b: str
    length_a: int
    length_b: int
    similarity: float
    common_prefix_chars: int
    common_suffix_chars: int
    sample_diffs: list[str]


@router.post(
    "/compare",
    response_model=CompareDocumentsResponse,
    summary="Compare two documents",
)
async def compare_documents(
    payload: CompareDocumentsRequest,
    service: DocumentService = Depends(get_document_service),
) -> CompareDocumentsResponse:
    try:
        cmp = await service.compare(
            payload.path_a, payload.path_b, max_chars=payload.max_chars
        )
    except PathValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message,
        ) from exc
    except ValidationAppError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc),
        ) from exc
    return CompareDocumentsResponse(
        path_a=cmp.path_a, path_b=cmp.path_b,
        length_a=cmp.length_a, length_b=cmp.length_b,
        similarity=cmp.similarity,
        common_prefix_chars=cmp.common_prefix_chars,
        common_suffix_chars=cmp.common_suffix_chars,
        sample_diffs=cmp.sample_diffs,
    )