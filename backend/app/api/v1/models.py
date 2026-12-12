"""Model management API.

Endpoints:

- ``GET  /api/v1/models``                    — cached list (refresh if empty)
- ``POST /api/v1/models/refresh``            — forced live refresh
- ``GET  /api/v1/models/status``             — provider reachability
- ``GET  /api/v1/models/runtime``            — concurrency/cancellation info
- ``GET  /api/v1/models/preferences``        — user model preferences
- ``PUT  /api/v1/models/preferences``        — update preferences
- ``PUT  /api/v1/models/active``             — set the active chat model
- ``GET  /api/v1/provider/config``           — provider configuration
- ``PUT  /api/v1/provider/config``           — update provider configuration
- ``GET  /api/v1/models/{model_name:path}``  — single model details

Static routes are declared before the dynamic ``{model_name:path}`` route
so that ``/models/status`` and friends never get swallowed by the detail
route.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_llm_manager, require_session_token
from ...llm.manager import LLMManager
from ...schemas.models import (
    ActiveModelUpdate,
    ModelListResponse,
    ModelMetadataRead,
    ModelPreferencesRead,
    ModelPreferencesUpdate,
    ProviderConfigRead,
    ProviderConfigUpdate,
    ProviderStatusRead,
    RuntimeInfoRead,
)
from ...services.models import ModelsService


router = APIRouter()


def _service(
    session: AsyncSession, manager: LLMManager
) -> ModelsService:
    return ModelsService(session, manager)


@router.get(
    "/models",
    response_model=ModelListResponse,
    summary="List discovered models",
)
async def list_models(
    refresh: bool = Query(
        default=False,
        description="Force a live refresh from the provider (otherwise uses the cache).",
    ),
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelListResponse:
    return await _service(session, manager).list_models(refresh=refresh)


@router.post(
    "/models/refresh",
    response_model=ModelListResponse,
    summary="Force a live model refresh",
    dependencies=[Depends(require_session_token)],
)
async def refresh_models(
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelListResponse:
    return await _service(session, manager).refresh_models()


@router.get(
    "/models/status",
    response_model=ProviderStatusRead,
    summary="Provider reachability",
)
async def provider_status(
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ProviderStatusRead:
    return await _service(session, manager).provider_status()


@router.get(
    "/models/runtime",
    response_model=RuntimeInfoRead,
    summary="Runtime concurrency and cancellation information",
)
async def runtime_info(
    manager: LLMManager = Depends(get_llm_manager),
) -> RuntimeInfoRead:
    return ModelsService(
        session=_raise_missing_session(), manager=manager
    ) if False else ModelsService(
        session=_UnusedSession(), manager=manager
    ).runtime_info()


@router.get(
    "/models/preferences",
    response_model=ModelPreferencesRead,
    summary="User model preferences",
)
async def get_preferences(
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelPreferencesRead:
    return await _service(session, manager).get_preferences()


@router.put(
    "/models/preferences",
    response_model=ModelPreferencesRead,
    summary="Update user model preferences",
    dependencies=[Depends(require_session_token)],
)
async def update_preferences(
    payload: ModelPreferencesUpdate,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelPreferencesRead:
    return await _service(session, manager).update_preferences(payload)


@router.put(
    "/models/active",
    response_model=ModelPreferencesRead,
    summary="Set the active chat model",
    dependencies=[Depends(require_session_token)],
)
async def set_active_model(
    payload: ActiveModelUpdate,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelPreferencesRead:
    return await _service(session, manager).set_active_model(payload.chat_model)


@router.get(
    "/provider/config",
    response_model=ProviderConfigRead,
    summary="Provider configuration",
)
async def get_provider_config(
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ProviderConfigRead:
    return await _service(session, manager).get_provider_config()


@router.put(
    "/provider/config",
    response_model=ProviderConfigRead,
    summary="Update provider configuration",
    dependencies=[Depends(require_session_token)],
)
async def update_provider_config(
    payload: ProviderConfigUpdate,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ProviderConfigRead:
    return await _service(session, manager).update_provider_config(payload)


@router.get(
    "/models/{model_name:path}",
    response_model=ModelMetadataRead,
    summary="Model details",
)
async def get_model(
    model_name: str,
    session: AsyncSession = Depends(get_db),
    manager: LLMManager = Depends(get_llm_manager),
) -> ModelMetadataRead:
    return await _service(session, manager).get_model(model_name)


# -- internal ---------------------------------------------------------

class _UnusedSession:
    """Placeholder passed to ModelsService when only ``runtime_info`` is used.

    ``ModelsService.runtime_info`` does not touch the session, but the
    constructor requires one. Passing this stub avoids a pointless
    database session allocation on the hot path.
    """

    async def execute(self, *_args, **_kwargs):  # pragma: no cover
        raise RuntimeError("This session stub must not be used for queries.")


def _raise_missing_session():  # pragma: no cover - defensive
    raise RuntimeError("Unreachable.")