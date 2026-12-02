"""Alembic environment: uses DATABASE_URL from app settings and Base.metadata."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.exercises.tables  # noqa: F401 – registers the catalogue tables on Base.metadata
import app.llm_gateway.tables  # noqa: F401 – llm_calls
import app.plans.tables  # noqa: F401 – plans
import app.profiles.tables  # noqa: F401 – users, profiles, setups
import app.tracking.tables  # noqa: F401 – session / set logs, pain flags, activities
from app.config import get_settings
from app.db import Base

config = context.config

if config.config_file_name is not None:
    # Keep the app's loggers working when migrations run in-process.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

config.set_main_option("sqlalchemy.url", get_settings().DATABASE_URL.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
