"""Aggregate versioned API router for PersonalOS AI."""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    agent,
    approvals,
    audit,
    browser,
    capabilities,
    conversations,
    documents,
    desktop,
    execution,
    filesystem,
    health,
    inference,
    info,
    integrations,
    knowledge,
    models,
    oauth_callback,
    search,
    session,
    settings,
    tasks,
)


api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(info.router, tags=["info"])
api_router.include_router(capabilities.router, tags=["capabilities"])
api_router.include_router(session.router, tags=["session"])
api_router.include_router(settings.router, tags=["settings"])
api_router.include_router(tasks.router, tags=["tasks"])
api_router.include_router(execution.router, tags=["execution"])
api_router.include_router(conversations.router, tags=["conversations"])
api_router.include_router(approvals.router, tags=["approvals"])
api_router.include_router(audit.router, tags=["audit"])
api_router.include_router(models.router, tags=["models"])
api_router.include_router(inference.router, tags=["inference"])
api_router.include_router(agent.router, tags=["agent"])
api_router.include_router(desktop.router, tags=["desktop"])
api_router.include_router(filesystem.router, tags=["filesystem"])
api_router.include_router(search.router, tags=["search"])
api_router.include_router(knowledge.router, tags=["knowledge"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(browser.router, tags=["browser"])
api_router.include_router(integrations.router, tags=["integrations"])
api_router.include_router(oauth_callback.router, tags=["oauth-callback"])