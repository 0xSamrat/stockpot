"""Async database engine and session factory.

One engine per process. `get_session` is the FastAPI dependency; workers use
`session_scope()` directly.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

import structlog
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

log = structlog.get_logger("app.db")


@lru_cache
def get_engine() -> AsyncEngine:
    """The engine, with the two settings a hosted Postgres actually needs.

    ⚠️ SUPABASE'S POOLER BREAKS asyncpg UNLESS PREPARED STATEMENTS ARE OFF.

    Supabase offers two connection strings. The pooled one (port 6543, host
    contains `pooler`) runs pgbouncer in TRANSACTION mode, which hands a
    different backend connection to each transaction. asyncpg prepares
    statements by name and caches them per connection, so the second query
    lands on a backend that has never heard of the statement and fails with
    `InvalidSQLStatementNameError` or `DuplicatePreparedStatementError`.

    It fails INTERMITTENTLY, under load, in production, and never on a laptop
    against local Postgres — the worst possible shape for a bug. Disabling the
    cache and giving each statement a unique name is the documented fix.

    Local Postgres is left alone: prepared statements are a real speed-up and
    there is no pooler in the way.
    """
    settings = get_settings()
    url = settings.database_url
    connect_args: dict = {}

    if _is_pooled(url):
        connect_args = {
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
            # Names must not collide across pooled backends either.
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid.uuid4()}__",
        }
        log.info("db.pooled_connection_detected", note="prepared statements disabled")

    return create_async_engine(
        url,
        echo=False,
        pool_pre_ping=True,  # a stale connection mid-demo is not a fun bug
        pool_size=10,
        max_overflow=5,
        connect_args=connect_args,
    )


def _is_pooled(url: str) -> bool:
    """True for a pgbouncer-style pooled URL — Supabase's is the one we care
    about, but the same reasoning holds for any transaction-mode pooler."""
    return "pooler." in url or ":6543/" in url


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency. Rolls back on exception, always closes."""
    async with get_sessionmaker()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """For workers and scripts. Commits on clean exit, rolls back on error."""
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
