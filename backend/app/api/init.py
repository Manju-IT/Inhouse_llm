"""HTTP layer package.

The HTTP layer is intentionally thin: it validates inputs (via Pydantic
schemas in later parts), delegates to application services, and returns
schema-validated responses. Business logic lives in :mod:`app.services`.

Shared FastAPI dependencies (settings, session token, database session)
are provided by :mod:`app.api.deps`.
"""