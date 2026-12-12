"""Enumerations used across persistence and business logic.

Stored as string columns. Valid values are enforced at the service layer.
"""

from __future__ import annotations

from enum import Enum


class TaskStatus(str, Enum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


TERMINAL_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {
        TaskStatus.COMPLETED,
        TaskStatus.PARTIALLY_COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
        TaskStatus.INTERRUPTED,
    }
)


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class StepKind(str, Enum):
    PLAN = "plan"
    TOOL_CALL = "tool_call"
    OBSERVATION = "observation"
    VERIFICATION = "verification"
    REPLAN = "replan"
    FINAL = "final"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class PlanStepKind(str, Enum):
    TOOL_CALL = "tool_call"
    FINAL = "final"
    ASK_USER = "ask_user"


class ObservationStatus(str, Enum):
    SUCCEEDED = "succeeded"
    EMPTY = "empty"
    PARTIAL = "partial"
    UNVERIFIED = "unverified"
    FAILED_RECOVERABLE = "failed_recoverable"
    FAILED_PERMANENT = "failed_permanent"
    NEEDS_APPROVAL = "needs_approval"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"
    SKIPPED = "skipped"


class EvidenceKind(str, Enum):
    FILE = "file"
    URL = "url"
    EMAIL = "email"
    SYSTEM = "system"
    TOOL_OUTPUT = "tool_output"


class FinalStatus(str, Enum):
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NEEDS_USER_INPUT = "needs_user_input"


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOCAL_REVERSIBLE = "local_reversible"
    LOCAL_DESTRUCTIVE = "local_destructive"
    EXTERNAL_WRITE = "external_write"
    SENSITIVE = "sensitive"
    PROHIBITED = "prohibited"


class PermissionDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    GRANTED = "granted"
    DENIED = "denied"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class AuditSeverity(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class TaskEventKind(str, Enum):
    TASK_STARTED = "task.started"
    PLAN_CREATED = "plan.created"
    PLAN_REVISED = "plan.revised"
    STEP_STARTED = "step.started"
    TOOL_SELECTED = "tool.selected"
    TOOL_EXECUTING = "tool.executing"
    OBSERVATION_RECEIVED = "observation.received"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_DECIDED = "approval.decided"
    STEP_COMPLETED = "step.completed"
    STEP_FAILED = "step.failed"
    VERIFICATION_FAILED = "verification.failed"
    REPLANNING = "replanning"
    TASK_CANCELLED = "task.cancelled"
    TASK_COMPLETED = "task.completed"
    TASK_FAILED = "task.failed"
    TASK_PARTIALLY_COMPLETED = "task.partially_completed"


# --- Phase 4 additions -------------------------------------------------


class FileKind(str, Enum):
    """Broad classification used by search filters and UI grouping."""

    DOCUMENT = "document"
    SOURCE_CODE = "source_code"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    ARCHIVE = "archive"
    BINARY = "binary"
    OTHER = "other"
    DIRECTORY = "directory"


class DocumentKind(str, Enum):
    """Specific format. Drives the parser registry in Phase 4 Part 2."""

    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    TXT = "txt"
    MARKDOWN = "markdown"
    CSV = "csv"
    JSON = "json"
    XML = "xml"
    HTML = "html"
    SOURCE_CODE = "source_code"
    ARCHIVE = "archive"
    UNKNOWN = "unknown"


class IndexStatus(str, Enum):
    PENDING = "pending"          # discovered, not yet extracted
    INDEXED = "indexed"          # extracted and chunked successfully
    STALE = "stale"              # on disk but changed since last index
    FAILED = "failed"            # extraction failed (see last_error)
    EXCLUDED = "excluded"        # excluded by rule (too large, excluded ext, etc.)
    DELETED = "deleted"          # no longer on disk; kept for audit


class IndexRunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ExtractionStatus(str, Enum):
    SUCCESS = "success"
    EMPTY = "empty"
    TOO_LARGE = "too_large"
    UNSUPPORTED = "unsupported"
    ERROR = "error"
    TIMED_OUT = "timed_out"


class SearchProviderName(str, Enum):
    PYTHON = "python"
    EVERYTHING = "everything"


class SearchMode(str, Enum):
    FILENAME = "filename"
    CONTENT = "content"
    MIXED = "mixed"