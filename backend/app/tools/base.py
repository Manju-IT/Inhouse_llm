
"""Typed tool base class and supporting types.

A tool is a class, not an instance. The registry stores tool classes,
and the executor validates arguments before executing tools.

Each tool declares:
- id: Globally unique identifier.
- name and description.
- category: Used for category-level permission scopes.
- risk: Used by the permission layer.
- side_effects: Used to determine retry safety.
- input_schema and output_schema: Pydantic models.
- timeout_seconds: Maximum execution time.
- retry_safe: Whether the tool can safely be retried.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, Awaitable, Callable

from pydantic import BaseModel

from ..config import Settings
from ..database.enums import RiskLevel


if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ..browser.manager import BrowserSessionManager
    from ..desktop.manager import DesktopManager
    from ..documents.registry import ExtractorRegistry
    from ..integrations.attachments import AttachmentService
    from ..integrations.registry import IntegrationRegistry
    from ..search.service import SearchService
    from ..services.document_service import DocumentService
    from .registry import ToolRegistry


class SideEffectKind(str, Enum):
    """What happens to the outside world when a tool succeeds."""

    NONE = "none"
    READ = "read"
    LOCAL_WRITE = "local_write"
    EXTERNAL_WRITE = "external_write"


class ToolPermanentError(Exception):
    """Non-retryable failure. The executor will not retry."""

    code = "tool_permanent_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message

        if code is not None:
            self.code = code


class ToolRecoverableError(Exception):
    """Retryable failure. The executor may retry within its bounds."""

    code = "tool_recoverable_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message

        if code is not None:
            self.code = code


@dataclass(frozen=True)
class ToolServices:
    """Composable services available to tools at execution time.

    All fields are optional so ToolContext can be created without
    full service wiring, for example when listing available tools.

    A tool requiring an unavailable service should raise
    ToolPermanentError with code='unavailable'.

    Type hints are stringified through TYPE_CHECKING to avoid
    importing application packages at runtime and potentially
    introducing circular imports.
    """

    extractor_registry: "ExtractorRegistry | None" = None
    search_service: "SearchService | None" = None
    document_service: "DocumentService | None" = None
    browser_manager: "BrowserSessionManager | None" = None
    integration_registry: "IntegrationRegistry | None" = None
    attachment_service: "AttachmentService | None" = None
    desktop_manager: "DesktopManager | None" = None


@dataclass(frozen=True)
class ToolContext:
    """Runtime context passed to tools.

    Contains application configuration, database session factory,
    tool registry, and optional application services.
    """

    settings: Settings
    session_factory: "async_sessionmaker[AsyncSession]"
    registry: "ToolRegistry"
    services: ToolServices = field(default_factory=ToolServices)
    progress: Callable[[str, str], Awaitable[None]] | None = None


class Tool(ABC):
    """Base class for all tools.

    Tools are defined as classes and registered with ToolRegistry.

    The executor is responsible for:
    - Validating input arguments.
    - Checking tool availability.
    - Checking permissions.
    - Applying timeout and retry policies.
    - Validating tool outputs.
    """

    # Tool metadata
    id: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    category: ClassVar[str]
    risk: ClassVar[RiskLevel]

    # Execution behavior
    side_effects: ClassVar[SideEffectKind] = SideEffectKind.READ
    timeout_seconds: ClassVar[float] = 30.0
    retry_safe: ClassVar[bool] = True

    # Pydantic schemas
    input_schema: ClassVar[type[BaseModel]]
    output_schema: ClassVar[type[BaseModel]]

    @classmethod
    def scope_candidates(
        cls,
        arguments: BaseModel | None,
    ) -> list[str]:
        """Return permission scopes, most specific first.

        Subclasses can override this method to implement
        argument-dependent permission scopes.
        """

        return [
            f"tool:{cls.id}",
            f"category:{cls.category}",
        ]

    @classmethod
    async def is_available(
        cls,
        context: ToolContext,
    ) -> tuple[bool, str | None]:
        """Return availability status and an optional explanation.

        Override this method when a tool depends on optional
        services or external integrations.

        Returns:
            A tuple containing:
            - bool: Whether the tool is available.
            - str | None: Optional explanation if unavailable.
        """

        return True, None

    @abstractmethod
    async def execute(
        self,
        arguments: BaseModel,
        context: ToolContext,
    ) -> BaseModel:
        """Execute the tool and return a validated output model.

        Args:
            arguments: Validated input arguments.
            context: Runtime application context.

        Returns:
            A Pydantic model matching the tool's output schema.

        Raises:
            ToolPermanentError:
                For non-retryable failures.

            ToolRecoverableError:
                For retryable failures.
        """

        raise NotImplementedError


def serialize_output(output: BaseModel) -> dict[str, Any]:
    """Return a JSON-safe dictionary for persistence and API transport."""

    return output.model_dump(mode="json")
