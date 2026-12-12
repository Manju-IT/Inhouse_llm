"""Conversation service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import MessageRole
from ..database.models import Conversation, Message
from ..database.repositories import ConversationRepository
from ..security.redaction import redact, redact_dict
from .audit import AuditService


class ConversationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ConversationRepository(session)
        self.audit = AuditService(session)

    async def create(
        self, *, title: str | None = None, model_name: str | None = None
    ) -> Conversation:
        conversation = Conversation(title=title, model_name=model_name)
        await self.repo.add(conversation)
        await self.audit.record(
            category="conversation",
            action="created",
            message=f"Conversation {conversation.id} created",
            conversation_id=conversation.id,
        )
        return conversation

    async def get(self, conversation_id: int) -> Conversation | None:
        return await self.repo.get_active(conversation_id)

    async def list_recent(self, limit: int = 50) -> list[Conversation]:
        return await self.repo.list_recent(limit=limit)

    async def update(
        self,
        conversation: Conversation,
        *,
        title: str | None = None,
        archived: bool | None = None,
    ) -> Conversation:
        if title is not None:
            conversation.title = title
        if archived is True and conversation.archived_at is None:
            conversation.archived_at = datetime.now(timezone.utc)
        elif archived is False:
            conversation.archived_at = None
        await self.session.flush()
        return conversation

    async def delete(self, conversation: Conversation) -> None:
        await self.repo.delete(conversation)
        await self.audit.record(
            category="conversation",
            action="deleted",
            message=f"Conversation {conversation.id} deleted",
        )

    async def add_message(
        self,
        conversation: Conversation,
        *,
        role: MessageRole,
        content: str = "",
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        task_id: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation.id,
            role=role.value,
            content=redact(content) or "",
            tool_name=tool_name,
            tool_call_id=tool_call_id,
            task_id=task_id,
            extra=redact_dict(extra) if extra else None,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def list_messages(
        self, conversation: Conversation, limit: int = 500
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.id.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())