"""FastAPI application factory and lifespan management for PersonalOS AI.

Startup order (Phase 6):

1. settings, dirs, logging, session token
2. engine + migrations (0001 … 0007)
3. LLM manager + concurrency override
4. tool registry (Phase 3 + 4 + 5 + 6, gated on ``integrations_enabled``)
5. Phase 4 singletons (extractor registry, provider registry, search,
   document, index service)
6. Phase 5 browser manager (probes availability lazily)
7. Phase 6 integration registry + attachment service
8. event bus + agent orchestrator (all services threaded)
9. background task runner (agent)
10. index worker + filesystem watcher

Shutdown stops in reverse order. Each step is individually guarded.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .agent.events import EventBus
from .agent.orchestrator import AgentOrchestrator
from .api.v1.router import api_router
from .browser.manager import BrowserSessionManager
from .config import Settings, get_settings
from .database.init import run_migrations
from .database.repositories import ModelRepository
from .database.session import create_engine, create_session_factory
from .documents.registry import default_registry as extractor_registry
from .errors import register_exception_handlers
from .indexing.service import IndexService
from .indexing.watcher import FilesystemWatcher
from .integrations.attachments import build_attachment_service
from .integrations.registry import build_registry as build_integration_registry
from .llm.manager import LLMManager
from .logging_config import configure_logging, request_id_var
from .search.providers.registry import ProviderRegistry
from .search.service import SearchService
from .services.document_service import DocumentService
from .tools.initial import register_initial_tools
from .tools.registry import default_registry as tool_registry
from .workers.index_worker import IndexWorker
from .workers.task_runner import TaskRunner


logger = logging.getLogger(__name__)


def _register_lifespan(app: FastAPI) -> None:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        settings: Settings = get_settings()
        settings.ensure_directories()
        configure_logging(settings.logging_level)

        logger.info(
            "personalos.startup",
            extra={
                "version": settings.app_version,
                "environment": settings.environment,
                "data_dir": str(settings.data_dir),
                "database_path": str(settings.database_path),
                "host": settings.host,
                "port": settings.port,
            },
        )

        _app.state.settings = settings
        _app.state.run_token = uuid.uuid4().hex
        _app.state.started_at = time.time()

        engine = create_engine(settings)
        session_factory = create_session_factory(engine)
        _app.state.db_engine = engine
        _app.state.session_factory = session_factory

        try:
            await asyncio.to_thread(run_migrations, settings)
        except Exception:
            logger.exception("db.migrations.failed")
            _app.state.db_engine = None
            _app.state.session_factory = None
            try:
                await engine.dispose()
            except Exception:
                logger.exception("db.engine.dispose_failed_after_migration_error")
            raise

        manager = LLMManager(settings)
        await manager.start()
        _app.state.llm_manager = manager

        try:
            async with session_factory() as session:
                config = await ModelRepository(session).get_provider("ollama")
                if config is not None and config.concurrency_limit != 1:
                    await manager.reconfigure_concurrency(
                        "ollama", config.concurrency_limit
                    )
        except Exception:
            logger.exception("llm.startup_config_failed")

        try:
            registered = register_initial_tools(
                tool_registry,
                integrations_enabled=settings.integrations_enabled,
                desktop_enabled=settings.enable_desktop_automation,
            )
            logger.info(
                "tools.registration_complete",
                extra={
                    "registered_now": registered,
                    "total": len(tool_registry),
                    "integrations_enabled": settings.integrations_enabled,
                },
            )
        except Exception:
            logger.exception("tools.registration_failed")
        _app.state.tool_registry = tool_registry

        _app.state.extractor_registry = extractor_registry

        provider_registry = ProviderRegistry(
            session_factory=session_factory, settings=settings
        )
        search_service = SearchService(
            session_factory=session_factory,
            settings=settings,
            registry=provider_registry,
            manager=manager,
        )
        document_service = DocumentService(
            settings=settings,
            extractor_registry=extractor_registry,
            session_factory=session_factory,
        )
        index_service = IndexService(
            session_factory=session_factory,
            settings=settings,
            extractor_registry=extractor_registry,
        )
        _app.state.provider_registry = provider_registry
        _app.state.search_service = search_service
        _app.state.document_service = document_service
        _app.state.index_service = index_service

        browser_manager = BrowserSessionManager(
            session_factory=session_factory, settings=settings
        )
        _app.state.browser_manager = browser_manager
        try:
            await browser_manager.start()
        except Exception:
            logger.exception("browser.start_failed")

        # Phase 6: integration registry + attachment service.
        integration_registry = build_integration_registry(
            settings,
            session_factory=session_factory,
            browser_manager=browser_manager,
        )
        _app.state.integration_registry = integration_registry
        try:
            registered_providers = integration_registry.list_names()
            logger.info(
                "integrations.registry_ready",
                extra={
                    "providers": registered_providers,
                    "count": len(registered_providers),
                },
            )
        except Exception:
            logger.exception("integrations.registry_inspect_failed")

        attachment_service = build_attachment_service(
            settings=settings,
            extractor_registry=extractor_registry,
            integration_registry=integration_registry,
        )
        _app.state.attachment_service = attachment_service

        desktop_manager = None
        if settings.enable_desktop_automation:
            try:
                from .desktop.manager import DesktopManager
                desktop_manager = DesktopManager(settings=settings)
                await desktop_manager.start()
            except Exception:
                logger.exception("desktop.start_failed")
                desktop_manager = None
        _app.state.desktop_manager = desktop_manager

        event_bus = EventBus()
        _app.state.event_bus = event_bus

        orchestrator = AgentOrchestrator(
            session_factory=session_factory,
            settings=settings,
            registry=tool_registry,
            manager=manager,
            event_bus=event_bus,
            extractor_registry=extractor_registry,
            search_service=search_service,
            document_service=document_service,
            browser_manager=browser_manager,
            integration_registry=integration_registry,
            attachment_service=attachment_service,
            desktop_manager=desktop_manager,
        )
        _app.state.agent_orchestrator = orchestrator

        task_runner = TaskRunner(
            session_factory=session_factory,
            poll_interval_seconds=settings.task_queue_poll_seconds,
            batch_size=1,
            event_bus=event_bus,
        )
        _app.state.task_runner = task_runner
        try:
            await task_runner.start(orchestrator.run)
        except Exception:
            logger.exception("task_runner.start_failed")

        index_worker = IndexWorker(
            session_factory=session_factory,
            settings=settings,
            index_service=index_service,
        )
        _app.state.index_worker = index_worker
        try:
            await index_worker.start()
        except Exception:
            logger.exception("index_worker.start_failed")

        watcher = FilesystemWatcher(
            session_factory=session_factory,
            settings=settings,
            index_service=index_service,
        )
        _app.state.watcher = watcher
        try:
            await watcher.start()
        except Exception:
            logger.exception("watcher.start_failed")

        try:
            yield
        finally:
            logger.info("personalos.shutdown")

            watcher_ref: FilesystemWatcher | None = getattr(_app.state, "watcher", None)
            if watcher_ref is not None:
                try:
                    await watcher_ref.stop()
                except Exception:
                    logger.exception("watcher.stop_failed")

            index_worker_ref: IndexWorker | None = getattr(_app.state, "index_worker", None)
            if index_worker_ref is not None:
                try:
                    await index_worker_ref.stop()
                except Exception:
                    logger.exception("index_worker.stop_failed")

            runner: TaskRunner | None = getattr(_app.state, "task_runner", None)
            if runner is not None:
                try:
                    await runner.stop()
                except Exception:
                    logger.exception("task_runner.stop_failed")

            if desktop_manager is not None:
                try:
                    await desktop_manager.stop()
                except Exception:
                    logger.exception("desktop.stop_failed")

            browser_ref: BrowserSessionManager | None = getattr(
                _app.state, "browser_manager", None
            )
            if browser_ref is not None:
                try:
                    await browser_ref.stop()
                except Exception:
                    logger.exception("browser.stop_failed")

            manager_ref: LLMManager | None = getattr(_app.state, "llm_manager", None)
            if manager_ref is not None:
                try:
                    await manager_ref.stop()
                except Exception:
                    logger.exception("llm.stop_failed")

            engine_ref = getattr(_app.state, "db_engine", None)
            if engine_ref is not None:
                try:
                    await engine_ref.dispose()
                except Exception:
                    logger.exception("db.engine.dispose_failed")

    app.router.lifespan_context = lifespan


def _register_request_id_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def _request_id_middleware(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID")
        request_id = incoming if incoming else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response


def _register_origin_guard(app: FastAPI, settings: Settings) -> None:
    allowed = {origin.lower().rstrip("/") for origin in settings.allowed_origins}
    state_changing_methods = {"POST", "PUT", "PATCH", "DELETE"}

    @app.middleware("http")
    async def _origin_guard(request: Request, call_next):
        # OAuth callback is exempt: the browser is arriving from
        # Google/Microsoft and will carry their origin (or no Origin
        # header at all for a top-level navigation). The state token is
        # the CSRF defense for this specific route.
        path = request.url.path
        is_oauth_callback = path.startswith(
            "/api/v1/integrations/oauth/callback/"
        )
        if not is_oauth_callback and request.method in state_changing_methods:
            origin = request.headers.get("origin")
            if origin:
                normalized = origin.strip().rstrip("/").lower()
                if normalized not in allowed:
                    logger.warning(
                        "security.origin.rejected",
                        extra={"origin": origin, "path": path},
                    )
                    return JSONResponse(
                        status_code=403,
                        content={
                            "error": {
                                "code": "origin_not_allowed",
                                "message": "Origin is not in the allowed list.",
                                "request_id": request_id_var.get(),
                                "details": {"origin": origin},
                            }
                        },
                    )
        return await call_next(request)


def _register_cors(app: FastAPI, settings: Settings) -> None:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Inference-Request-Id"],
        max_age=600,
    )


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )

    _register_cors(app, settings)
    _register_origin_guard(app, settings)
    _register_request_id_middleware(app)

    register_exception_handlers(app)
    _register_lifespan(app)

    app.include_router(api_router, prefix="/api/v1")

    return app


app = create_app()