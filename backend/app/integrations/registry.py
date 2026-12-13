"""Integration provider registry.

Holds one instance of each provider. Instantiation is deferred until
first use. Provider modules are imported lazily so that a missing
optional dependency (e.g. missing ``msal``) only affects its own
provider, not the entire registry.
"""

from __future__ import annotations

import importlib
import logging
from typing import TYPE_CHECKING, Callable

from ..config import Settings
from ..database.enums import IntegrationCategory
from .base import IntegrationProvider
from .credentials import CredentialStore


if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ..browser.manager import BrowserSessionManager


logger = logging.getLogger(__name__)


ProviderFactory = Callable[
    [
        Settings,
        CredentialStore,
        "async_sessionmaker[AsyncSession] | None",
        "BrowserSessionManager | None",
    ],
    IntegrationProvider,
]


class IntegrationRegistry:
    def __init__(
        self,
        *,
        settings: Settings,
        credentials: CredentialStore,
        session_factory: "async_sessionmaker[AsyncSession] | None" = None,
        browser_manager: "BrowserSessionManager | None" = None,
    ) -> None:
        self.settings = settings
        self.credentials = credentials
        self.session_factory = session_factory
        self.browser_manager = browser_manager
        self._factories: dict[str, ProviderFactory] = {}
        self._instances: dict[str, IntegrationProvider] = {}

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, factory: ProviderFactory) -> None:
        name = getattr(factory, "_provider_name", None)
        if not name:
            raise ValueError(
                "Provider factory must have a '_provider_name' attribute."
            )
        if name in self._factories:
            raise ValueError(f"Provider already registered: {name}")
        self._factories[name] = factory

    def _get(self, provider_name: str) -> IntegrationProvider | None:
        instance = self._instances.get(provider_name)
        if instance is not None:
            return instance
        factory = self._factories.get(provider_name)
        if factory is None:
            return None
        try:
            provider = factory(
                self.settings,
                self.credentials,
                self.session_factory,
                self.browser_manager,
            )
        except Exception:
            logger.exception(
                "integration.provider_init_failed",
                extra={"provider": provider_name},
            )
            return None
        self._instances[provider_name] = provider
        return provider

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    def get(self, provider_name: str) -> IntegrationProvider | None:
        return self._get(provider_name)

    def require(self, provider_name: str) -> IntegrationProvider:
        provider = self._get(provider_name)
        if provider is None:
            from .errors import IntegrationNotFoundError

            raise IntegrationNotFoundError(
                f"Integration provider not registered: {provider_name}"
            )
        return provider

    def list_all(self) -> list[IntegrationProvider]:
        result: list[IntegrationProvider] = []
        for name in list(self._factories.keys()):
            instance = self._get(name)
            if instance is not None:
                result.append(instance)
        result.sort(key=lambda p: p.provider.value)
        return result

    def list_by_category(
        self, category: IntegrationCategory
    ) -> list[IntegrationProvider]:
        return [p for p in self.list_all() if p.category == category.value]

    def list_names(self) -> list[str]:
        return sorted(self._factories.keys())

    def __contains__(self, provider_name: str) -> bool:
        return provider_name in self._factories


def _register_builtin_providers(registry: IntegrationRegistry) -> None:
    for module_name in (
        "gmail",
        "outlook",
        "gdrive",
        "google_calendar",
        "outlook_calendar",
    ):
        try:
            module = importlib.import_module(
                f".{module_name}", package="app.integrations"
            )
        except ImportError as exc:
            logger.info(
                "integration.provider_module_missing",
                extra={"module": module_name, "error": str(exc)[:200]},
            )
            continue
        factory = getattr(module, "factory", None)
        if factory is None:
            logger.warning(
                "integration.provider_missing_factory",
                extra={"module": module_name},
            )
            continue
        try:
            registry.register(factory)
        except Exception:
            logger.exception(
                "integration.provider_register_failed",
                extra={"module": module_name},
            )


def build_registry(
    settings: Settings,
    *,
    session_factory: "async_sessionmaker[AsyncSession] | None" = None,
    browser_manager: "BrowserSessionManager | None" = None,
) -> IntegrationRegistry:
    credentials = CredentialStore(service_prefix=settings.keyring_service_prefix)
    registry = IntegrationRegistry(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )
    if settings.integrations_enabled:
        try:
            _register_builtin_providers(registry)
        except Exception:
            logger.exception("integration.builtin_registration_failed")
    return registry