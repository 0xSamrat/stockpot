"""P4-04 — the timer wheel. Two Redis sorted sets, no Celery beat.

    ZADD auction:close    <close_unix_ts>  <listing_id>
    ZADD delivery:timeout <deadline_ts>    <listing_id>

The scheduler ticks once a second and asks for everything due.

**Why a Lua script rather than ZRANGEBYSCORE then ZREM.** Those two commands
are not atomic. Between them, a second scheduler — or the same one restarting
mid-tick, which P11-06 does deliberately — can read the same listing and close
it twice. The script below reads and removes in one shot, so a listing is
handed to exactly one caller. The state machine still refuses a double close,
but defence in depth is cheap here and the failure mode is a corrupted auction
on stage.

Restart-safe by construction: the ZSET lives in Redis with appendonly on, so a
scheduler that dies mid-tick loses nothing. Anything it had already popped is
protected by the state machine.
"""

from __future__ import annotations

from datetime import UTC, datetime

import redis.asyncio as aioredis
import structlog

log = structlog.get_logger("app.exchange.timers")

AUCTION_CLOSE = "auction:close"
DELIVERY_TIMEOUT = "delivery:timeout"

# Read and remove in one atomic step. Returns the ids it claimed.
_POP_DUE_LUA = """
local due = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', ARGV[1],
                       'LIMIT', 0, tonumber(ARGV[2]))
if #due > 0 then
  redis.call('ZREM', KEYS[1], unpack(due))
end
return due
"""


def _ts(when: datetime) -> float:
    if when.tzinfo is None:
        raise ValueError("timer deadlines must be timezone-aware (UTC)")
    return when.timestamp()


async def schedule(
    redis: aioredis.Redis, key: str, listing_id: str, when: datetime
) -> None:
    """Put a listing on a timer. Re-scheduling the same id moves its deadline
    rather than adding a duplicate — that is ZADD's natural behaviour and it is
    what we want."""
    await redis.zadd(key, {str(listing_id): _ts(when)})
    log.info("timer.scheduled", key=key, listing_id=str(listing_id), due_at=when)


async def cancel(redis: aioredis.Redis, key: str, listing_id: str) -> bool:
    removed = await redis.zrem(key, str(listing_id))
    return bool(removed)


async def pop_due(
    redis: aioredis.Redis,
    key: str,
    *,
    now: datetime | None = None,
    limit: int = 100,
) -> list[str]:
    """Atomically claim everything due at or before `now`.

    Each id is returned to exactly one caller, even with several schedulers
    running or one restarting mid-tick.
    """
    now = now or datetime.now(UTC)
    script = redis.register_script(_POP_DUE_LUA)
    claimed = await script(keys=[key], args=[_ts(now), limit])
    return [c if isinstance(c, str) else c.decode() for c in claimed]


async def peek(redis: aioredis.Redis, key: str) -> list[tuple[str, float]]:
    """Everything pending, soonest first. For the dashboard and for debugging
    a demo that has gone quiet."""
    rows = await redis.zrange(key, 0, -1, withscores=True)
    return [(m if isinstance(m, str) else m.decode(), s) for m, s in rows]


async def seconds_until_next(
    redis: aioredis.Redis, key: str, *, now: datetime | None = None
) -> float | None:
    """How long until the next timer is due, or None if the wheel is empty.

    ⚠️ THIS IS WHAT KEEPS A METERED REDIS AFFORDABLE.

    Polling once a second costs ~2.6 million commands a month and spends
    almost all of them discovering that nothing is due. Asking when to wake up
    instead costs ONE extra command per wake and lets the scheduler sleep
    through the quiet — which, in a market that trades a few times an hour, is
    nearly all of the time.

    Latency does not suffer; it improves. A fixed slow tick closes an auction
    up to a whole tick late. Sleeping until the deadline closes it ON it.

    Negative means overdue — the caller should tick immediately.
    """
    rows = await redis.zrange(key, 0, 0, withscores=True)
    if not rows:
        return None
    _member, score = rows[0]
    return score - _ts(now or datetime.now(UTC))
