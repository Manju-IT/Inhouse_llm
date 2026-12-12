"""Repository for :class:`~app.database.models.conversation.Conversation`."""

from __future__ import annotations

from sqlalchemy import select

from .base import BaseRepository
from ..models import Conversation


class ConversationRepository(BaseRepository[Conversation]):
    model = Conversation

    async def list_recent(self, limit: int = 50) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_active(self, conversation_id: int) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.archived_at.is_(None),
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()