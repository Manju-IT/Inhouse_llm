"""Conversation and message API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, require_session_token
from ...errors import NotFoundError
from ...schemas.conversations import (
    ConversationCreate,
    ConversationList,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
    MessageList,
    MessageRead,
)
from ...services.conversations import ConversationService


router = APIRouter(prefix="/conversations")


@router.post(
    "",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a conversation",
    dependencies=[Depends(require_session_token)],
)
async def create_conversation(
    payload: ConversationCreate,
    session: AsyncSession = Depends(get_db),
) -> ConversationRead:
    conversation = await ConversationService(session).create(
        title=payload.title, model_name=payload.model_name
    )
    await session.commit()
    return ConversationRead.model_validate(conversation)


@router.get("", response_model=ConversationList, summary="List conversations")
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
) -> ConversationList:
    items = await ConversationService(session).list_recent(limit=limit)
    return ConversationList(
        items=[ConversationRead.model_validate(c) for c in items],
        total=len(items),
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationRead,
    summary="Get a conversation",
)
async def get_conversation(
    conversation_id: int,
    session: AsyncSession = Depends(get_db),
) -> ConversationRead:
    conversation = await ConversationService(session).get(conversation_id)
    if conversation is None:
        raise NotFoundError(f"Conversation not found: {conversation_id}")
    return ConversationRead.model_validate(conversation)


@router.patch(
    "/{conversation_id}",
    response_model=ConversationRead,
    summary="Update a conversation",
    dependencies=[Depends(require_session_token)],
)
async def update_conversation(
    conversation_id: int,
    payload: ConversationUpdate,
    session: AsyncSession = Depends(get_db),
) -> ConversationRead:
    service = ConversationService(session)
    conversation = await service.get(conversation_id)
    if conversation is None:
        raise NotFoundError(f"Conversation not found: {conversation_id}")
    await service.update(
        conversation, title=payload.title, archived=payload.archived
    )
    await session.commit()
    return ConversationRead.model_validate(conversation)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a conversation",
    dependencies=[Depends(require_session_token)],
)
async def delete_conversation(
    conversation_id: int,
    session: AsyncSession = Depends(get_db),
) -> Response:
    service = ConversationService(session)

    conversation = await service.get(conversation_id)

    if conversation is None:
        raise NotFoundError(
            f"Conversation not found: {conversation_id}"
        )

    await service.delete(conversation)
    await session.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{conversation_id}/messages",
    response_model=MessageList,
    summary="List messages in a conversation",
)
async def list_messages(
    conversation_id: int,
    limit: int = Query(default=500, ge=1, le=2000),
    session: AsyncSession = Depends(get_db),
) -> MessageList:
    service = ConversationService(session)
    conversation = await service.get(conversation_id)
    if conversation is None:
        raise NotFoundError(f"Conversation not found: {conversation_id}")
    items = await service.list_messages(conversation, limit=limit)
    return MessageList(
        items=[MessageRead.model_validate(m) for m in items],
        total=len(items),
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageRead,
    status_code=status.HTTP_201_CREATED,
    summary="Append a message",
    dependencies=[Depends(require_session_token)],
)
async def append_message(
    conversation_id: int,
    payload: MessageCreate,
    session: AsyncSession = Depends(get_db),
) -> MessageRead:
    service = ConversationService(session)
    conversation = await service.get(conversation_id)
    if conversation is None:
        raise NotFoundError(f"Conversation not found: {conversation_id}")
    message = await service.add_message(
        conversation,
        role=payload.role,
        content=payload.content,
        tool_name=payload.tool_name,
        tool_call_id=payload.tool_call_id,
        task_id=payload.task_id,
        extra=payload.extra,
    )
    await session.commit()
    return MessageRead.model_validate(message)