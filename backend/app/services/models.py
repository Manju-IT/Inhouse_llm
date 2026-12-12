"""Model-management service.

Bridges the LLM manager, the SQLite cache, and user preferences. Every
value returned to the API is either measured from the live provider or
read from persisted state — nothing is fabricated.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.repositories import ModelRepository
from ..errors import NotFoundError, ValidationAppError
from ..llm.contracts import ModelCapabilities, ModelMetadata
from ..llm.errors import ProviderError
from ..llm.manager import LLMManager
from ..schemas.models import (
    ModelCapabilitiesRead,
    ModelListResponse,
    ModelMetadataRead,
    ModelPreferencesRead,
    ModelPreferencesUpdate,
    ProviderConfigRead,
    ProviderConfigUpdate,
    ProviderStatusRead,
    RuntimeInfoRead,
)


logger = logging.getLogger(__name__)


_DEFAULT_PROVIDER = "ollama"


def _capabilities_to_read(cap: ModelCapabilities) -> ModelCapabilitiesRead:
    return ModelCapabilitiesRead(
        text_generation=cap.text_generation,
        streaming=cap.streaming,
        tool_calling=cap.tool_calling,
        structured_output=cap.structured_output,
        vision=cap.vision,
        embeddings=cap.embeddings,
        reasoning=cap.reasoning,
        known_limitations=cap.known_limitations,
    )


def _metadata_to_read(meta: ModelMetadata) -> ModelMetadataRead:
    return ModelMetadataRead(
        provider_id=meta.provider_id,
        name=meta.name,
        family=meta.family,
        parameter_size=meta.parameter_size,
        quantization=meta.quantization,
        size_bytes=meta.size_bytes,
        modified_at=meta.modified_at,
        context_length=meta.context_length,
        capabilities=_capabilities_to_read(meta.capabilities),
    )


class ModelsService:
    def __init__(
        self,
        session: AsyncSession,
        manager: LLMManager,
    ) -> None:
        self.session = session
        self.manager = manager
        self.repo = ModelRepository(session)

    # ------------------------------------------------------------------
    # Provider status
    # ------------------------------------------------------------------

    async def provider_status(
        self, provider_id: str = _DEFAULT_PROVIDER
    ) -> ProviderStatusRead:
        status = await self.manager.check_status(provider_id)
        return ProviderStatusRead(
            provider_id=status.provider_id,
            reachable=status.reachable,
            version=status.version,
            error_code=status.error_code,
            error_message=status.error_message,
        )

    # ------------------------------------------------------------------
    # Model listing
    # ------------------------------------------------------------------

    async def list_models(
        self,
        *,
        provider_id: str = _DEFAULT_PROVIDER,
        refresh: bool = False,
    ) -> ModelListResponse:
        cached = await self.repo.list_discovered(provider_id)
        cached_empty = len(cached) == 0

        if refresh or cached_empty:
            try:
                live_models = await self.manager.list_models(
                    provider_id=provider_id, refresh=True
                )
            except ProviderError as exc:
                logger.warning(
                    "models.live_discovery_failed",
                    extra={"code": exc.code, "message": exc.message},
                )
                if cached_empty:
                    return ModelListResponse(
                        provider_id=provider_id,
                        models=[],
                        discovered_at=None,
                        source="empty",
                    )
                return ModelListResponse(
                    provider_id=provider_id,
                    models=[
                        _metadata_to_read(self._row_to_metadata(provider_id, row))
                        for row in cached
                    ],
                    discovered_at=(
                        cached[0].discovered_at.isoformat() if cached else None
                    ),
                    source="cache",
                )

            await self.repo.replace_discovered(
                provider_id,
                [m.model_dump(mode="python") for m in live_models],
            )
            await self.session.commit()
            return ModelListResponse(
                provider_id=provider_id,
                models=[_metadata_to_read(m) for m in live_models],
                discovered_at=datetime.now(timezone.utc).isoformat(),
                source="live",
            )

        return ModelListResponse(
            provider_id=provider_id,
            models=[
                _metadata_to_read(self._row_to_metadata(provider_id, row))
                for row in cached
            ],
            discovered_at=(
                cached[0].discovered_at.isoformat() if cached else None
            ),
            source="cache",
        )

    async def refresh_models(
        self, provider_id: str = _DEFAULT_PROVIDER
    ) -> ModelListResponse:
        return await self.list_models(provider_id=provider_id, refresh=True)

    async def get_model(
        self, name: str, provider_id: str = _DEFAULT_PROVIDER
    ) -> ModelMetadataRead:
        cached = await self.repo.get_discovered(provider_id, name)
        if cached is not None:
            return _metadata_to_read(self._row_to_metadata(provider_id, cached))

        # Cache miss — try to refresh from the provider.
        try:
            await self.refresh_models(provider_id=provider_id)
        except ProviderError as exc:
            raise NotFoundError(
                f"Model not found and provider unreachable: {name}",
                details={"code": exc.code},
            ) from exc

        cached = await self.repo.get_discovered(provider_id, name)
        if cached is None:
            raise NotFoundError(f"Model not found: {name}")
        return _metadata_to_read(self._row_to_metadata(provider_id, cached))

    # ------------------------------------------------------------------
    # User preferences
    # ------------------------------------------------------------------

    async def get_preferences(
        self, provider_id: str = _DEFAULT_PROVIDER
    ) -> ModelPreferencesRead:
        prefs = await self.repo.get_preferences(provider_id)
        if prefs is None:
            return ModelPreferencesRead(provider_id=provider_id)
        return ModelPreferencesRead(
            provider_id=prefs.provider_id,
            chat_model=prefs.chat_model,
            planner_model=prefs.planner_model,
            embedding_model=prefs.embedding_model,
            vision_model=prefs.vision_model,
            temperature=prefs.temperature,
            context_length=prefs.context_length,
            output_limit=prefs.output_limit,
            request_timeout_seconds=prefs.request_timeout_seconds,
            keep_alive=prefs.keep_alive,
            capability_overrides=prefs.capability_overrides,
        )

    async def update_preferences(
        self,
        payload: ModelPreferencesUpdate,
        provider_id: str = _DEFAULT_PROVIDER,
    ) -> ModelPreferencesRead:
        changes = {
            k: v
            for k, v in payload.model_dump(exclude_unset=True).items()
            if v is not None
        }
        if not changes:
            return await self.get_preferences(provider_id)

        # Validate any referenced model names against the discovered set.
        model_fields = ("chat_model", "planner_model", "embedding_model", "vision_model")
        referenced = [changes[f] for f in model_fields if f in changes and changes[f]]
        if referenced:
            discovered = await self.repo.list_discovered(provider_id)
            names = {row.name for row in discovered}
            missing = [name for name in referenced if name not in names]
            if missing:
                # Try one refresh before failing — the user may have just
                # installed the model with `ollama pull`.
                try:
                    refreshed = await self.manager.list_models(
                        provider_id=provider_id, refresh=True
                    )
                    await self.repo.replace_discovered(
                        provider_id,
                        [m.model_dump(mode="python") for m in refreshed],
                    )
                    await self.session.commit()
                    names = {m.name for m in refreshed}
                    missing = [name for name in referenced if name not in names]
                except ProviderError as exc:
                    logger.warning(
                        "models.validate_pref_refresh_failed",
                        extra={"code": exc.code},
                    )
                if missing:
                    raise ValidationAppError(
                        "Referenced model(s) not installed: " + ", ".join(missing),
                        details={"missing": missing},
                    )

        await self.repo.update_preferences(provider_id, changes)
        await self.session.commit()
        return await self.get_preferences(provider_id)

    async def set_active_model(
        self,
        model_name: str | None,
        provider_id: str = _DEFAULT_PROVIDER,
    ) -> ModelPreferencesRead:
        if model_name is None:
            await self.repo.update_preferences(
                provider_id, {"chat_model": None}
            )
            await self.session.commit()
            return await self.get_preferences(provider_id)

        discovered = await self.repo.list_discovered(provider_id)
        names = {row.name for row in discovered}
        if model_name not in names:
            try:
                refreshed = await self.manager.list_models(
                    provider_id=provider_id, refresh=True
                )
                await self.repo.replace_discovered(
                    provider_id,
                    [m.model_dump(mode="python") for m in refreshed],
                )
                await self.session.commit()
                names = {m.name for m in refreshed}
            except ProviderError as exc:
                raise NotFoundError(
                    f"Model not found and provider unreachable: {model_name}",
                    details={"code": exc.code},
                ) from exc

        if model_name not in names:
            raise NotFoundError(f"Model not installed: {model_name}")

        await self.repo.update_preferences(
            provider_id, {"chat_model": model_name}
        )
        await self.session.commit()
        return await self.get_preferences(provider_id)

    # ------------------------------------------------------------------
    # Provider configuration
    # ------------------------------------------------------------------

    async def get_provider_config(
        self, provider_id: str = _DEFAULT_PROVIDER
    ) -> ProviderConfigRead:
        config = await self.repo.get_or_create_provider(provider_id)
        # Commit so a new provider row is not lost if the request errors later.
        await self.session.commit()
        return ProviderConfigRead(
            provider_id=config.provider_id,
            enabled=config.enabled,
            base_url=config.base_url,
            request_timeout_seconds=config.request_timeout_seconds,
            concurrency_limit=config.concurrency_limit,
            keep_alive=config.keep_alive,
        )

    async def update_provider_config(
        self,
        payload: ProviderConfigUpdate,
        provider_id: str = _DEFAULT_PROVIDER,
    ) -> ProviderConfigRead:
        changes = {
            k: v
            for k, v in payload.model_dump(exclude_unset=True).items()
            if v is not None
        }
        await self.repo.update_provider(provider_id, changes)
        if "concurrency_limit" in changes:
            await self.manager.reconfigure_concurrency(
                provider_id, int(changes["concurrency_limit"])
            )
        await self.session.commit()
        return await self.get_provider_config(provider_id)

    # ------------------------------------------------------------------
    # Runtime information
    # ------------------------------------------------------------------

    def runtime_info(self) -> RuntimeInfoRead:
        raw = self.manager.runtime_info()
        return RuntimeInfoRead(
            active_inference=raw.get("active_inference", {}),
            concurrency_limit=raw.get("concurrency_limit", {}),
            pending_cancellations=raw.get("pending_cancellations", 0),
            last_discovery_at=raw.get("last_discovery_at", {}),
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _row_to_metadata(self, provider_id: str, row: Any) -> ModelMetadata:
        caps_raw = row.capabilities or {}
        caps = ModelCapabilities(
            text_generation=caps_raw.get("text_generation"),
            streaming=caps_raw.get("streaming"),
            tool_calling=caps_raw.get("tool_calling"),
            structured_output=caps_raw.get("structured_output"),
            vision=caps_raw.get("vision"),
            embeddings=caps_raw.get("embeddings"),
            reasoning=caps_raw.get("reasoning"),
            known_limitations=tuple(caps_raw.get("known_limitations") or ()),
        )
        return ModelMetadata(
            provider_id=provider_id,
            name=row.name,
            family=row.family,
            parameter_size=row.parameter_size,
            quantization=row.quantization,
            size_bytes=row.size_bytes,
            modified_at=row.modified_at,
            capabilities=caps,
            context_length=row.context_length,
            raw_metadata=row.raw_metadata or {},
        )