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
from app.exchange import service, timers
from app.logging import configure_logging

log = structlog.get_logger("app.workers.scheduler")

# Default only. `SCHEDULER_TICK_SECONDS` overrides it — see app/config.py for
# what this costs on a metered Redis.
TICK_SECONDS = 1.0


def tick_seconds() -> float:
    from app.config import get_settings

    return get_settings().scheduler_tick_seconds


def idle_ceiling_seconds() -> float:
    """Longest we ever sleep, even with an empty wheel. A timer written by
    ANOTHER process does not wake this loop, so the ceiling bounds how quickly
    that is noticed — and because we re-read the deadline on waking, it does
    not make auctions close late."""
    from app.config import get_settings

    return get_settings().scheduler_idle_ceiling_seconds


async def tick() -> tuple[list[str], float | None]:
    """One pass. Returns the listing ids resolved, and how long until the next
    timer is due (None if the wheel is empty)."""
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

            closed = await service.close_due_listings(session, redis)
            # Ask WHEN to wake up, rather than waking up to find out.
            next_in = await timers.seconds_until_next(redis, timers.AUCTION_CLOSE)
            return closed, next_in
    finally:
        await redis.aclose()


async def run(stop: asyncio.Event) -> None:
    """Sleep until the next auction is due, not on a fixed drumbeat.

    ⚠️ THIS IS WHY A METERED REDIS SURVIVES.

    A fixed 1-second tick costs ~2.6 million commands a month and spends
    almost every one of them learning that nothing is due. Sleeping until the
    next deadline costs one extra command per wake and skips the quiet — which
    in a market trading a few times an hour is nearly all of it.

    Latency gets BETTER, not worse. A fixed slow tick closes an auction up to
    a whole tick late; waking on the deadline closes it on time.

    `scheduler_tick_seconds` is now the FLOOR, not the period: never busier
    than that, and never quieter than `IDLE_CEILING_SECONDS` — the ceiling
    exists so a timer written by another process is still noticed.
    """
    floor = tick_seconds()
    ceiling = idle_ceiling_seconds()
    log.info("scheduler.started", min_tick=floor, idle_ceiling=ceiling)
    while not stop.is_set():
        wait = floor
        try:
            closed, next_in = await tick()
            if closed:
                log.info("scheduler.tick", closed=len(closed), listing_ids=closed)

            # Nothing scheduled -> doze. Otherwise sleep to the deadline,
            # clamped so we are never busier than the floor nor quieter than
            # the ceiling.
            wait = ceiling if next_in is None else min(max(next_in, floor), ceiling)
        except Exception:
            # Never let one bad tick kill the loop. A dead scheduler means
            # auctions that never close, which on stage looks like a hung app.
            log.exception("scheduler.tick_failed")

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=wait)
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
