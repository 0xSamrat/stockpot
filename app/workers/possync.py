"""POS sync worker — keeps a connected till in step with reality.

    every 30 minutes:  ask each real till what has been sold  ->  orders
                       rebuild the usage rollup               ->  daily rates

⚠️ WHY THIS EXISTS. Connecting a till pulls its data ONCE and then nothing
ever refreshed it. That matters because **the agent trades while nobody is
watching** — a kitchen that sold all through lunch would have its agent
reasoning on breakfast numbers, and offering to sell paneer that was cooked
two hours ago.

⚠️ ITS OWN INTERVAL, DELIBERATELY. The brain ticks every 10 seconds; hanging
this off that would hammer Square's API for nothing. Stock does not change 360
times an hour. Thirty minutes is plenty, and a human who wants it sooner has
`POST /onboarding/sync` behind a button.

⚠️ REAL TILLS ONLY. A sample kitchen has no till to read. Its starter history
was a one-time gift at signup, and re-running a generator on a timer would let
invented sales quietly accumulate as though the kitchen were trading — the
opposite of the labelling rule everything else here follows. The cost of that
choice is written down in docs/05-RISKS.md rather than hidden: sample data
ages, and the fix is real sales, not more invented ones.

No cron, no Celery. A loop that does the work, sleeps, and repeats — the same
shape as `app/workers/brain.py` and `app/workers/scheduler.py`.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.logging import configure_logging
from app.models import PosConnection
from app.sync.service import sync_all

log = structlog.get_logger("app.workers.possync")

# Providers that represent an actual till somewhere. `fake` is sample data and
# has nothing to be pulled from.
REAL_PROVIDERS = ("square", "marketman")


def tick_seconds() -> float:
    return get_settings().pos_sync_seconds


async def real_pos_restaurant_ids(
    session: AsyncSession, *, only: list[uuid.UUID] | None = None
) -> list[uuid.UUID]:
    """Kitchens with a till worth asking. Sample connections are skipped.

    `only` narrows it — the same reason `sync_all` takes it: so a test cannot
    wander into whatever real connections happen to be sitting in the
    developer's database and start calling Square.
    """
    query = select(PosConnection.restaurant_id).where(
        PosConnection.provider.in_(REAL_PROVIDERS)
    )
    if only is not None:
        query = query.where(PosConnection.restaurant_id.in_(only))
    rows = (await session.execute(query)).all()
    return [r[0] for r in rows]


async def sweep_once(
    *,
    session: AsyncSession | None = None,
    only: list[uuid.UUID] | None = None,
) -> dict:
    """One pass over every real till. Returns what changed.

    `sync_all` already isolates failures per kitchen, so one expired token
    cannot stop the rest — which is exactly the property that matters once
    this runs unattended.
    """

    async def _run(s: AsyncSession) -> dict:
        ids = await real_pos_restaurant_ids(s, only=only)
        if not ids:
            return {"kitchens": 0, "orders": 0}
        results = await sync_all(s, restaurant_ids=ids)
        await s.commit()
        return {
            "kitchens": len(results),
            "orders": sum(r.orders_inserted for r in results),
        }

    if session is not None:
        return await _run(session)
    async with session_scope() as owned:
        return await _run(owned)


async def run(stop: asyncio.Event) -> None:
    every = tick_seconds()
    log.info("possync.started", tick_seconds=every)
    while not stop.is_set():
        try:
            out = await sweep_once()
            # Quiet unless something actually arrived. A line every 30 minutes
            # saying "nothing happened" trains you to stop reading the log.
            if out["orders"]:
                log.info("possync.tick", **out)
        except Exception:
            # A dead sync worker must not take the app down with it. The market
            # keeps running on the numbers it has.
            log.exception("possync.tick_failed")

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)
    log.info("possync.stopped")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    await run(stop)


if __name__ == "__main__":
    asyncio.run(main())
