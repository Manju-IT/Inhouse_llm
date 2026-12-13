"""Enumerations used across persistence and business logic."""

from __future__ import annotations

from enum import Enum


# --- Phase 1 -----------------------------------------------------------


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


# --- Phase 4 -----------------------------------------------------------


class FileKind(str, Enum):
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
    PENDING = "pending"
    INDEXED = "indexed"
    STALE = "stale"
    FAILED = "failed"
    EXCLUDED = "excluded"
    DELETED = "deleted"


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


# --- Phase 6 -----------------------------------------------------------


class IntegrationProvider(str, Enum):
    """Concrete providers that Phase 6 implements or falls back from."""

    GMAIL = "gmail"
    OUTLOOK = "outlook"
    GDRIVE = "gdrive"
    GOOGLE_CALENDAR = "google_calendar"
    OUTLOOK_CALENDAR = "outlook_calendar"


class IntegrationCategory(str, Enum):
    EMAIL = "email"
    DRIVE = "drive"
    CALENDAR = "calendar"


class IntegrationStatus(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    NEEDS_REAUTH = "needs_reauth"
    ERROR = "error"


class IntegrationAuthKind(str, Enum):
    API = "api"
    BROWSER = "browser"


class IntegrationCapability(str, Enum):
    EMAIL_SEARCH = "email_search"
    EMAIL_READ = "email_read"
    EMAIL_ATTACHMENTS = "email_attachments"
    EMAIL_OPEN = "email_open"
    DRIVE_SEARCH = "drive_search"
    DRIVE_READ = "drive_read"
    DRIVE_DOWNLOAD = "drive_download"
    CALENDAR_READ = "calendar_read"
    CALENDAR_DETAILS = "calendar_details"


class IntegrationItemType(str, Enum):
    EMAIL = "email"
    FILE = "file"
    EVENT = "event"