"""Database bootstrap: run Alembic migrations during startup.

The application treats Alembic as the source of truth for schema. At
startup the lifespan handler invokes :func:`run_migrations`, which is a
synchronous wrapper around ``alembic.command.upgrade`` and is dispatched
to a worker thread from :mod:`app.main` so that it does not block the
event loop.

Running ``upgrade head`` on every startup is idempotent:

- Fresh database → creates the initial schema.
- Older revision → applies pending migrations.
- At head       → no-op.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from ..config import Settings


logger = logging.getLogger(__name__)


def _alembic_config(settings: Settings) -> Config:
    """Build an Alembic Config that targets the app's SQLite database."""
    backend_root = Path(__file__).resolve().parents[2]
    alembic_ini = backend_root / "alembic.ini"
    if not alembic_ini.is_file():
        raise FileNotFoundError(
            f"alembic.ini not found at {alembic_ini}. "
            "Is the backend layout intact?"
        )

    cfg = Config(str(alembic_ini))
    cfg.attributes["preserve_app_logging"] = True
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{settings.database_path}")
    return cfg


def run_migrations(settings: Settings) -> None:
    """Apply all pending Alembic migrations up to ``head``.

    This function is synchronous by design: it is invoked from a background
    thread by the application lifespan.
    """
    settings.ensure_directories()
    cfg = _alembic_config(settings)
    logger.info(
        "db.migrations.begin",
        extra={"database_path": str(settings.database_path)},
    )
    command.upgrade(cfg, "head")
    logger.info("db.migrations.complete")