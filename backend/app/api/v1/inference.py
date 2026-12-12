"""Chat inference API.

Endpoints:

- ``POST /api/v1/inference/chat``   — non-streaming JSON response.
- ``POST /api/v1/inference/stream`` — Server-Sent Events streaming.
- ``POST /api/v1/inference/cancel`` — cancel an in-flight streaming request.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_llm_manager, get_settings_dep, require_session_token
from ...config import Settings
from ...llm.manager import LLMManager
from ...schemas.inference import (
    CancelRequestInput,
    CancelResponse,
    ChatRequestInput,
    ChatResponseOutput,
    StreamEventOutput,
)
from ...services.inference import InferenceService


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/inference")


def _format_sse(event: StreamEventOutput) -> str:
    data = json.dumps(event.model_dump(), ensure_ascii=False)
    return f"event: {event.kind}\ndata: {data}\n\n"


@router.post(
    "/chat",
    response_model=ChatResponseOutput,
    summary="Non-streaming chat completion",
    dependencies=[Depends(require_session_token)],
)
async def chat(
    payload: ChatRequestInput,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
    settings: Settings = Depends(get_settings_dep),
) -> ChatResponseOutput:
    service = InferenceService(session, manager, settings)
    prepared = await service.prepare(payload)
    return await service.chat(prepared)


@router.post(
    "/stream",
    summary="Streaming chat completion (Server-Sent Events)",
    dependencies=[Depends(require_session_token)],
)
async def stream_chat(
    payload: ChatRequestInput,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
    settings: Settings = Depends(get_settings_dep),
) -> StreamingResponse:
    service = InferenceService(session, manager, settings)
    prepared = await service.prepare(payload)

    async def _generator():
        async for event in service.stream(prepared):
            try:
                yield _format_sse(event)
            except Exception:  # pragma: no cover - client disconnected
                logger.info("inference.stream.client_disconnected")
                return

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Inference-Request-Id": prepared.request_id,
        },
    )


@router.post(
    "/cancel",
    response_model=CancelResponse,
    summary="Cancel an in-flight streaming request",
    dependencies=[Depends(require_session_token)],
)
async def cancel(
    payload: CancelRequestInput,
    manager: LLMManager = Depends(get_llm_manager),
) -> CancelResponse:
    cancelled = manager.cancel(payload.request_id)
    return CancelResponse(cancelled=cancelled, request_id=payload.request_id)