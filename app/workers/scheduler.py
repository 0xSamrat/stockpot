"""P4-04 — the scheduler. Auction close and delivery timeouts on a 1s tick.

No Celery beat. Two Redis sorted sets and a loop (docs/01-ARCHITECTURE.md):

    ZADD auction:close    <close_unix_ts>  <listing_id>
    ZADD delivery:timeout <deadline_ts>    <listing_id>

Restart-safe, which P11-06 tests on purpose by killing this process mid-auction:

  - Deadlines live in Redis with appendonly on, so nothing is lost on restart.
  - `pop_due` reads and removes atomically in Lua, so a listing is handed to
    exactly one caller even if two schedulers overlap during a restart.
  - `close_listing` swallows `AlreadyInState`, so a listing that was closed
    just before the crash is not treated as an error afterwards.
  - One failing listing is logged and skipped; the rest of the tick still runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal

import structlog

from app.bus import make_redis
from app.config import get_settings
from app.db import get_engine, session_scope
from app.exchange import service
from app.logging import configure_logging

log = structlog.get_logger("app.workers.scheduler")

# Default only. `SCHEDULER_TICK_SECONDS` overrides it — see app/config.py for
# what this costs on a metered Redis.
TICK_SECONDS = 1.0


def tick_seconds() -> float:
    from app.config import get_settings

    return get_settings().scheduler_tick_seconds


async def tick() -> list[str]:
    """One pass. Returns the listing ids resolved."""
    redis = make_redis()
    try:
        async with session_scope() as session:
            # Lapse any approval nobody answered. THE MARKET MUST NOT WAIT ON
            # A PHONE — an owner who is not looking at their messages costs
            # one bid, never the exchange.
            from app.approvals import expire_due

            expired = await expire_due(session)
            if expired:
                log.info("scheduler.approvals_expired", count=len(expired))

            return await service.close_due_listings(session, redis)
    finally:
        await redis.aclose()


async def run(stop: asyncio.Event) -> None:
    every = tick_seconds()
    log.info("scheduler.started", tick_seconds=every)
    while not stop.is_set():
        try:
            closed = await tick()
            if closed:
                log.info("scheduler.tick", closed=len(closed), listing_ids=closed)
        except Exception:
            # Never let one bad tick kill the loop. A dead scheduler means
            # auctions that never close, which on stage looks like a hung app.
            log.exception("scheduler.tick_failed")

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)
    log.info("scheduler.stopped")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    try:
        await run(stop)
    finally:
        await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
