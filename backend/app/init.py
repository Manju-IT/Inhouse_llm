"""PersonalOS AI backend package.

This package contains the FastAPI application, configuration, logging,
error handling, and (in later parts of Phase 1) the database, schemas,
security, services, and API routers.

Module boundaries:

- app.api        HTTP layer, dependencies, versioned routers.
- app.config     Central configuration loaded from environment / .env.
- app.database   SQLAlchemy engine, sessions, base, models, repositories
                 (added in Part 2 of Phase 1).
- app.schemas    Pydantic v2 schemas (added in Part 3).
- app.security   Path validation, redaction, risk levels, permissions,
                 origin/session helpers (added in Part 3).
- app.services   Application services (added in Part 3).
- app.workers    Background task runner (added in Part 3).
- app.tools      Central tool registry (Phase 1 stub, extended in later phases).
- app.agent      Agent orchestrator (introduced in Phase 3).
- app.llm        Model provider abstraction (introduced in Phase 2).
"""

__version__ = "0.1.0"