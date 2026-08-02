"""Alembic environment — async, driven by app.config.

Uses the same asyncpg URL the app uses, so there is no second driver and no
second connection string to keep in sync.
"""

from __future__ import annotations

import asyncio
import uuid
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.config import get_settings
from app.db import _is_pooled

# Importing the package registers every model on Base.metadata.
from app.models import Base  # noqa: F401  (side-effect import)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # ⚠️ ALEMBIC BUILDS ITS OWN ENGINE, SO IT MISSED THE POOLER FIX.
    #
    # `app/db.py` disables prepared statements on a pgbouncer-style URL,
    # because transaction-mode pooling hands each transaction a different
    # backend and asyncpg's per-connection statement cache then names
    # statements the new backend has never heard of. That protection lives on
    # the app's engine; this one is constructed separately and had none.
    #
    # Supabase has since dropped IPv4 on the DIRECT connection, so "just
    # migrate against 5432" — which is what docs/07-DEPLOY.md says — now times
    # out for most people. Migrating through the pooler is the only route
    # left, which makes this the difference between a migration that works and
    # one that fails intermittently, in production, and never on a laptop.
    section = config.get_section(config.config_ini_section, {})
    connect_args: dict = {}
    if _is_pooled(section.get("sqlalchemy.url", "")):
        connect_args = {
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid.uuid4()}__",
        }

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
