"""Alembic environment for LeadScout.

The URL is taken from `leadscout.config`/`leadscout.db` rather than alembic.ini so
that migrations and the CLI can never point at different databases, and so the
relative `sqlite:///data/leadscout.sqlite` default resolves against the repo root
the same way `leadscout` resolves it.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from leadscout.db import _resolve_sqlite_path, get_engine
from leadscout.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    from leadscout.config import get_settings

    return _resolve_sqlite_path(get_settings().database_url)


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
