"""Async repositories for PersonalOS AI."""

from __future__ import annotations

from .agent_plan import AgentPlanRepository
from .approval import ApprovalRepository
from .audit import AuditRepository
from .chunk_embedding import ChunkEmbeddingRepository
from .conversation import ConversationRepository
from .file_chunk import FileChunkRepository
from .index_run import IndexRunRepository
from .indexed_file import IndexedFileRepository
from .integration import (
    IntegrationAccountRepository,
    OAuthStateRepository,
)
from .model import ModelRepository
from .recovery import RecoveryRepository
from .search_root import SearchRootRepository
from .settings import SettingsRepository
from .task import TaskRepository
from .task_event import TaskEventRepository


__all__ = [
    "AgentPlanRepository",
    "ApprovalRepository",
    "AuditRepository",
    "ChunkEmbeddingRepository",
    "ConversationRepository",
    "FileChunkRepository",
    "IndexRunRepository",
    "IndexedFileRepository",
    "IntegrationAccountRepository",
    "ModelRepository",
    "OAuthStateRepository",
    "RecoveryRepository",
    "SearchRootRepository",
    "SettingsRepository",
    "TaskEventRepository",
    "TaskRepository",
]