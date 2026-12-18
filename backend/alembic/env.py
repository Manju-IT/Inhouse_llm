"""Alembic environment for PersonalOS AI.

The database URL is always resolved from the application settings so that
CLI-driven migrations (``alembic upgrade head``) and application-driven
migrations (startup) always target the same SQLite file.

Models are imported to register them on ``Base.metadata`` for autogenerate
support in future revisions.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import get_settings
from app.database.base import Base  # noqa: F401  (registers metadata)
from app.database import models as _models  # noqa: F401  (import side-effects)


config = context.config

# Application startup already configures logging. Do not replace its
# handlers or disable its loggers when migrations run in-process.
if config.config_file_name is not None and not config.attributes.get("preserve_app_logging", False):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _resolve_url() -> str:
    settings = get_settings()
    return f"sqlite:///{settings.database_path}"


config.set_main_option("sqlalchemy.url", _resolve_url())

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting to the database."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live SQLite connection."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = config.get_main_option("sqlalchemy.url")
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()