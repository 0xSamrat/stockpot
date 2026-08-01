"""Resource brain worker — the loop that makes the market run by itself.

    tick     find what is spoiling or running short   -> signals
    publish  turn each signal into an auction          -> listings
    agents   every other kitchen decides and bids      -> bids

Then the scheduler closes each auction on its timer, and settlement charges on
delivery. Nobody touches anything.

⚠️ WHY ALL THREE STEPS LIVE HERE.
`docs/01-ARCHITECTURE.md` puts agents in their own process consuming
`market.events`, and for production that is right. But on 31 Jul a demo run
found that NOTHING published signals into listings in the running app, and the
agent worker was a stub — so a surplus auction could never appear on its own.
Both gaps were invisible: no error, just a market that never did anything.

Running the loop end to end in one worker means the whole chain either works or
fails loudly. The seam is still there — `run_market_round` is the same call the
agent worker would make off the bus.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal as signalmod

import structlog

from app.agents import build_deliberator
from app.agents.runner import run_market_round
from app.brain import tick
from app.brain.publish import publish_signals
from app.bus import make_redis
from app.config import get_settings
from app.db import get_engine, session_scope
from app.logging import configure_logging

log = structlog.get_logger("app.workers.brain")

# Stock does not change every second, and signals are deduped per day, so a
# slow tick is plenty. Fast enough that a demo does not wait.
# Default only. `BRAIN_TICK_SECONDS` overrides it — see app/config.py.
TICK_SECONDS = 10.0


def tick_seconds() -> float:
    from app.config import get_settings

    return get_settings().brain_tick_seconds


# How long a brain-created auction stays open. Short enough to watch on a
# 2:30 video, long enough for a judge to read the reasoning.
AUCTION_SECONDS = 30


async def tick_once(deliberator=None) -> dict:
    """One full pass: notice, list, bid. Returns what happened."""
    deliberator = deliberator or build_deliberator()
    redis = make_redis()
    try:
        async with session_scope() as session:
            results = await tick.tick_all(session)
            emitted = sum(r.emitted for r in results)

            published = await publish_signals(
                session, redis, closes_in_seconds=AUCTION_SECONDS
            )
            listed = [p for p in published if p.listed]

            # Consider EVERY open auction, not just the ones just created.
            # An agent that lost parcel 1 is free again once it closes, and
            # should be able to bid on parcel 2 — which only happens if it
            # gets another look. This is also how a real agent behaves: it
            # watches the market rather than glancing at it once.
            from sqlalchemy import select

            from app.models import Listing

            open_ids = (
                (
                    await session.execute(
                        select(Listing.id).where(Listing.status == "open")
                    )
                )
                .scalars()
                .all()
            )

            bids = 0
            for listing_id in open_ids:
                turns = await run_market_round(
                    session, redis, deliberator, listing_id=listing_id
                )
                bids += sum(1 for t in turns if t.bid)

        return {"signals": emitted, "listed": len(listed), "bids": bids}
    finally:
        await redis.aclose()


async def run(stop: asyncio.Event) -> None:
    every = tick_seconds()
    log.info("brain.started", tick_seconds=every)
    while not stop.is_set():
        try:
            out = await tick_once()
            if out["signals"] or out["listed"]:
                log.info("brain.tick", **out)
        except Exception:
            # A dead brain means an empty market. Log it, breathe, carry on.
            log.exception("brain.tick_failed")

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)
    log.info("brain.stopped")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signalmod.SIGINT, signalmod.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    try:
        await run(stop)
    finally:
        await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
