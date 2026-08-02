"""FastAPI application.

IMPORTANT (docs/01-ARCHITECTURE.md): agent LLM calls must NOT run inside
request handlers. They block the event loop and the dashboard freezes
mid-demo. Agents live in `worker-agents` only.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from app.api import (
    demo_router,
    exchange_router,
    fulfilment_router,
    judge_router,
    kitchens_router,
    linq_webhooks_router,
    onboarding_router,
    payouts_admin_router,
    payouts_router,
    provenance_router,
    stock_router,
    web_router,
    webhooks_router,
)
from app.api.events import broadcaster
from app.bus import make_redis
from app.config import describe_dsn, get_settings
from app.db import get_engine
from app.logging import configure_logging, request_id_middleware
from app.workers import brain, possync, scheduler

log = structlog.get_logger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")

    # Say out loud what is on and what is off. A silently disabled integration
    # is how you reach hour 30 believing something works.
    # SAY WHICH DATABASE. The single most confusing thing about having a
    # local Postgres and a cloud one is not knowing which is live — a seed
    # that "did nothing" usually went to the other one.
    log.info(
        "app.datastores",
        database=describe_dsn(settings.database_url),
        redis=describe_dsn(settings.redis_url),
    )
    log.info(
        "app.starting",
        env=settings.env,
        currency=settings.currency,
        integrations_enabled=settings.enabled_integrations(),
        integrations_disabled=settings.disabled_integrations(),
    )
    # One reader for the whole process, fanning out to every browser.
    await broadcaster.start()

    # Close auctions on their timer. Separate process in production; in-process
    # by default so ONE command gives a working demo.
    stop_workers = asyncio.Event()
    tasks: list[asyncio.Task] = []
    if settings.run_scheduler_in_api:
        tasks.append(asyncio.create_task(scheduler.run(stop_workers)))
        log.info("app.scheduler_in_process")
    if settings.run_brain_in_api:
        tasks.append(asyncio.create_task(brain.run(stop_workers)))
        log.info("app.brain_in_process")

    # Keep connected tills in step. Its own slow interval — see possync.py.
    if settings.run_pos_sync_in_api:
        tasks.append(asyncio.create_task(possync.run(stop_workers)))
        log.info("app.pos_sync_in_process")

    yield

    stop_workers.set()
    for task in tasks:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    await broadcaster.stop()
    await get_engine().dispose()
    log.info("app.stopped")


app = FastAPI(title="Stockpot", version="0.1.0", lifespan=lifespan)
app.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)

# The Next.js app runs on a DIFFERENT ORIGIN — localhost:3000 in development,
# a Vercel domain in production — so the browser blocks every call until the
# API says otherwise.
#
# ⚠️ NEVER `allow_origins=["*"]` HERE. This API accepts a kitchen's API key in
# a header; a wildcard would let any page on the internet call it with a key it
# had got hold of. The allowed origins are listed explicitly and come from
# config, so production cannot inherit a development wildcard.
#
# `allow_credentials` is on because the SSE stream and Supabase session cookies
# both need it — and a wildcard origin is not even legal alongside it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["X-API-Key", "Content-Type", "Authorization"],
    # So the browser can read our request id when something goes wrong.
    expose_headers=["X-Request-ID"],
)
app.include_router(demo_router)
app.include_router(exchange_router)
app.include_router(fulfilment_router)
app.include_router(judge_router)
app.include_router(kitchens_router)
app.include_router(linq_webhooks_router)
app.include_router(onboarding_router)
app.include_router(payouts_router)
app.include_router(payouts_admin_router)
app.include_router(provenance_router)
app.include_router(stock_router)
app.include_router(webhooks_router)
app.include_router(web_router)


async def _check_db() -> tuple[bool, str | None]:
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, None


async def _check_redis() -> tuple[bool, str | None]:
    redis = make_redis()
    try:
        await redis.ping()
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        await redis.aclose()
    return True, None


@app.get("/health")
async def health() -> JSONResponse:
    """Liveness + dependency check. Returns 503 if a dependency is down, so
    `make up` failures surface immediately rather than at first query."""
    settings = get_settings()
    db_ok, db_err = await _check_db()
    redis_ok, redis_err = await _check_redis()
    healthy = db_ok and redis_ok

    body: dict[str, object] = {
        "status": "ok" if healthy else "degraded",
        "db": "ok" if db_ok else "down",
        "redis": "ok" if redis_ok else "down",
        "env": settings.env,
        "currency": settings.currency,
        # So `make check` can refuse to let you record in the wrong mode.
        "agent_mode": settings.agent_mode if settings.openai_api_key else "rules",
        "integrations": settings.integrations(),
    }
    if db_err:
        body["db_error"] = db_err
    if redis_err:
        body["redis_error"] = redis_err

    return JSONResponse(body, status_code=200 if healthy else 503)
