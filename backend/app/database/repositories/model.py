"""Repository for provider configuration, discovered models, and user
model preferences.

The three tables are always used together — resolving an active model
requires the discovered set; refreshing the set requires a provider row;
preferences reference discovered models — so they live in a single
repository. This avoids three tiny classes that only differ in table
name and keeps the service layer simple.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select

from .base import BaseRepository
from ..models import (
    DiscoveredModel,
    ModelPreference,
    ProviderConfig,
)


class ModelRepository(BaseRepository[ProviderConfig]):
    model = ProviderConfig

    # ------------------------------------------------------------------
    # Provider configuration
    # ------------------------------------------------------------------

    async def get_provider(self, provider_id: str) -> ProviderConfig | None:
        stmt = select(ProviderConfig).where(
            ProviderConfig.provider_id == provider_id
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_or_create_provider(self, provider_id: str) -> ProviderConfig:
        existing = await self.get_provider(provider_id)
        if existing is not None:
            return existing
        config = ProviderConfig(
            provider_id=provider_id,
            enabled=True,
            concurrency_limit=1,
        )
        self.session.add(config)
        await self.session.flush()
        return config

    async def update_provider(
        self, provider_id: str, changes: dict[str, Any]
    ) -> ProviderConfig:
        config = await self.get_or_create_provider(provider_id)
        allowed = {
            "enabled",
            "base_url",
            "request_timeout_seconds",
            "concurrency_limit",
            "keep_alive",
            "extra",
        }
        for key, value in changes.items():
            if key in allowed:
                setattr(config, key, value)
        await self.session.flush()
        return config

    # ------------------------------------------------------------------
    # Discovered models
    # ------------------------------------------------------------------

    async def list_discovered(self, provider_id: str) -> list[DiscoveredModel]:
        stmt = (
            select(DiscoveredModel)
            .where(DiscoveredModel.provider_id == provider_id)
            .order_by(DiscoveredModel.name.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_discovered(
        self, provider_id: str, name: str
    ) -> DiscoveredModel | None:
        stmt = select(DiscoveredModel).where(
            DiscoveredModel.provider_id == provider_id,
            DiscoveredModel.name == name,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def replace_discovered(
        self,
        provider_id: str,
        models: list[dict[str, Any]],
    ) -> int:
        """Replace the cached model set for a provider.

        Each entry in ``models`` is expected to be the result of
        ``ModelMetadata.model_dump(mode="python")``. Existing rows for the
        provider are deleted and re-inserted. Returns the number of rows
        written.

        This is safe because the cache is not the source of truth for any
        model; only ``ModelPreference`` rows reference names, and Part 3
        rejects preference updates that point at models absent from the
        just-refreshed set.
        """
        await self.session.execute(
            delete(DiscoveredModel).where(
                DiscoveredModel.provider_id == provider_id
            )
        )
        now = datetime.now(timezone.utc)
        for entry in models:
            capabilities = entry.get("capabilities") or {}
            if hasattr(capabilities, "model_dump"):
                capabilities = capabilities.model_dump()
            row = DiscoveredModel(
                provider_id=provider_id,
                name=entry["name"],
                family=entry.get("family"),
                parameter_size=entry.get("parameter_size"),
                quantization=entry.get("quantization"),
                size_bytes=entry.get("size_bytes"),
                modified_at=entry.get("modified_at"),
                context_length=entry.get("context_length"),
                capabilities=capabilities,
                raw_metadata=entry.get("raw_metadata") or {},
                discovered_at=now,
            )
            self.session.add(row)
        await self.session.flush()
        return len(models)

    async def purge_discovered(self, provider_id: str) -> int:
        result = await self.session.execute(
            delete(DiscoveredModel).where(
                DiscoveredModel.provider_id == provider_id
            )
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    # ------------------------------------------------------------------
    # Model preferences
    # ------------------------------------------------------------------

    async def get_preferences(
        self, provider_id: str
    ) -> ModelPreference | None:
        stmt = select(ModelPreference).where(
            ModelPreference.provider_id == provider_id
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_or_create_preferences(
        self, provider_id: str
    ) -> ModelPreference:
        existing = await self.get_preferences(provider_id)
        if existing is not None:
            return existing
        prefs = ModelPreference(provider_id=provider_id)
        self.session.add(prefs)
        await self.session.flush()
        return prefs

    async def update_preferences(
        self, provider_id: str, changes: dict[str, Any]
    ) -> ModelPreference:
        prefs = await self.get_or_create_preferences(provider_id)
        allowed = {
            "chat_model",
            "planner_model",
            "embedding_model",
            "vision_model",
            "temperature",
            "context_length",
            "output_limit",
            "request_timeout_seconds",
            "keep_alive",
            "capability_overrides",
        }
        for key, value in changes.items():
            if key in allowed:
                setattr(prefs, key, value)
        await self.session.flush()
        return prefs