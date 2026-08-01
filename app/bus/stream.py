"""Redis Streams helper — publish and consume on `market.events`.

Why Streams and not pub/sub (docs/01-ARCHITECTURE.md): pub/sub is
fire-and-forget. An agent restarting during a publish never sees the listing —
a silently lost bid, and on stage, a mysteriously empty auction.

Three crash-safety properties this module guarantees, in the order a consumer
applies them on startup:

1. **Own pending first.** Read id "0" drains messages this consumer already
   received but never acked (it died mid-handler). A naive ">"-only loop would
   skip these forever, which is exactly the P11-06 failure drill.
2. **Then other consumers' pending.** XAUTOCLAIM steals messages idle longer
   than `min_idle_ms` from consumers that are gone.
3. **Then new messages**, via XREADGROUP ">" with BLOCK.

XACK happens only after the handler returns cleanly. A handler that raises
leaves the message pending, so it is redelivered rather than lost.

**Use BLOCK, never a polling loop.** And one connection per consumer: BLOCK
holds the connection for its duration, so six consumer groups sharing one
connection would serialise into up to 30s of latency on a 30s auction.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import redis.asyncio as aioredis
import structlog
from redis.exceptions import ResponseError

from app.bus.events import EVENT_MODELS, STREAM, Event, EventType
from app.config import get_settings

log = structlog.get_logger("app.bus")

# How long a message must sit unacked before another consumer may claim it.
DEFAULT_MIN_IDLE_MS = 30_000
# Default only. `SSE_BLOCK_MS` overrides it. A longer block means fewer
# commands against a metered Redis and NO loss of latency — XREADGROUP returns
# the instant a message arrives; the block is only how long it waits when
# nothing is happening. See app/config.py.
DEFAULT_BLOCK_MS = 5_000
DEFAULT_BATCH = 10


@dataclass(frozen=True)
class Envelope:
    """One message off the stream."""

    message_id: str
    event_type: str
    payload: dict[str, Any]
    event: Event | None  # parsed model, or None for an unknown event type
    redelivered: bool


Handler = Callable[[Envelope], Awaitable[None]]


def make_redis(url: str | None = None) -> aioredis.Redis:
    """A new connection. Callers own it and must close it.

    Deliberately not cached: each blocking consumer needs its own.
    """
    settings = get_settings()
    # ⚠️ THE SOCKET TIMEOUT MUST OUTLAST THE LONGEST BLOCKING READ.
    #
    # XREAD/XREADGROUP hold the connection open for `sse_block_ms`. If the
    # socket gives up first, the client raises TimeoutError, reconnects and
    # retries — which on a hosted Redis costs EXTRA billed commands and fills
    # the log with errors that look like an outage. Caught on Upstash on
    # 1 Aug: a 30s block against a shorter socket timeout.
    #
    # The margin covers a slow round trip to the region.
    block_seconds = settings.sse_block_ms / 1000
    return aioredis.from_url(
        url or settings.redis_url,
        decode_responses=True,
        health_check_interval=30,
        socket_timeout=block_seconds + 15,
        socket_connect_timeout=10,
        retry_on_timeout=True,
    )


async def ensure_group(
    redis: aioredis.Redis, group: str, *, stream: str = STREAM
) -> None:
    """Idempotent XGROUP CREATE with MKSTREAM."""
    try:
        await redis.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        log.info("bus.group_created", group=group, stream=stream)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def publish(
    redis: aioredis.Redis,
    event_type: EventType,
    event: Event,
    *,
    stream: str = STREAM,
) -> str:
    """XADD one event. Returns the message id."""
    message_id: str = await redis.xadd(
        stream,
        {"type": str(event_type), "data": event.model_dump_json()},
    )
    log.info(
        "bus.published",
        event_type=str(event_type),
        message_id=message_id,
        stream=stream,
    )
    return message_id


def _parse(message_id: str, fields: dict[str, str], *, redelivered: bool) -> Envelope:
    event_type = fields.get("type", "")
    payload: dict[str, Any] = json.loads(fields.get("data", "{}"))
    known = event_type in set(EventType)
    model = EVENT_MODELS.get(EventType(event_type)) if known else None
    return Envelope(
        message_id=message_id,
        event_type=event_type,
        payload=payload,
        event=model.model_validate(payload) if model else None,
        redelivered=redelivered,
    )


async def _dispatch(
    redis: aioredis.Redis,
    group: str,
    entries: Sequence[tuple[str, dict[str, str]]],
    handler: Handler,
    *,
    stream: str,
    redelivered: bool,
) -> tuple[int, int]:
    """Run the handler over a batch, acking only what succeeds.

    Returns (delivered, handled). They differ whenever a handler raises, and
    the caller must loop on `delivered` — counting only successes would spin
    forever on a message that always fails.
    """
    delivered = 0
    handled = 0
    for message_id, fields in entries:
        delivered += 1
        try:
            envelope = _parse(message_id, fields, redelivered=redelivered)
        except Exception:
            # Unparseable message would otherwise be redelivered forever.
            log.exception("bus.unparseable", message_id=message_id, group=group)
            await redis.xack(stream, group, message_id)
            continue

        try:
            await handler(envelope)
        except Exception:
            # No XACK — stays pending, gets redelivered.
            log.exception(
                "bus.handler_failed",
                message_id=message_id,
                group=group,
                event_type=envelope.event_type,
            )
            continue

        await redis.xack(stream, group, message_id)
        handled += 1
    return delivered, handled


async def _drain_own_pending(
    redis: aioredis.Redis,
    group: str,
    consumer: str,
    handler: Handler,
    *,
    stream: str,
    batch: int,
) -> tuple[int, int]:
    """Re-handle messages this consumer received but never acked."""
    delivered_total = 0
    handled_total = 0
    last_id = "0"
    while True:
        response = await redis.xreadgroup(
            groupname=group,
            consumername=consumer,
            streams={stream: last_id},
            count=batch,
        )
        entries = response[0][1] if response else []
        if not entries:
            return delivered_total, handled_total
        delivered, handled = await _dispatch(
            redis, group, entries, handler, stream=stream, redelivered=True
        )
        delivered_total += delivered
        handled_total += handled
        # Advance past this page. Without this, messages the handler keeps
        # rejecting stay at the head of the PEL and this loop never ends.
        last_id = entries[-1][0]


async def _claim_stale(
    redis: aioredis.Redis,
    group: str,
    consumer: str,
    handler: Handler,
    *,
    stream: str,
    batch: int,
    min_idle_ms: int,
) -> tuple[int, int]:
    """Take over messages abandoned by consumers that died."""
    result = await redis.xautoclaim(
        name=stream,
        groupname=group,
        consumername=consumer,
        min_idle_time=min_idle_ms,
        start_id="0-0",
        count=batch,
    )
    # Redis 6.2 returns 2 elements, 7.0+ returns 3.
    entries = result[1] if len(result) > 1 else []
    if not entries:
        return 0, 0
    log.info("bus.claimed_stale", group=group, count=len(entries))
    return await _dispatch(
        redis, group, entries, handler, stream=stream, redelivered=True
    )


async def consume(
    group: str,
    consumer: str,
    handler: Handler,
    *,
    stop: asyncio.Event | None = None,
    redis: aioredis.Redis | None = None,
    stream: str = STREAM,
    block_ms: int | None = None,
    batch: int = DEFAULT_BATCH,
    min_idle_ms: int = DEFAULT_MIN_IDLE_MS,
    max_messages: int | None = None,
) -> int:
    """Consume until `stop` is set (or `max_messages` handled, for tests).

    Returns the number of messages successfully handled and acked.
    """
    stop = stop or asyncio.Event()
    # Resolved here, not in the signature, so SSE_BLOCK_MS is read at call
    # time rather than frozen at import.
    block = block_ms if block_ms is not None else get_settings().sse_block_ms
    owns_connection = redis is None
    redis = redis or make_redis()
    delivered = 0
    handled = 0

    try:
        await ensure_group(redis, group, stream=stream)

        d, h = await _drain_own_pending(
            redis, group, consumer, handler, stream=stream, batch=batch
        )
        delivered += d
        handled += h

        d, h = await _claim_stale(
            redis,
            group,
            consumer,
            handler,
            stream=stream,
            batch=batch,
            min_idle_ms=min_idle_ms,
        )
        delivered += d
        handled += h

        while not stop.is_set():
            # Bound on DELIVERED, not handled. A handler that always raises
            # never increments `handled`, and bounding on that would block here
            # forever.
            if max_messages is not None and delivered >= max_messages:
                break

            response = await redis.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams={stream: ">"},
                count=batch,
                block=block,
            )
            if not response:
                # BLOCK timed out. In bounded mode (tests) that means the
                # stream is drained, so stop; in normal mode, block again.
                if max_messages is not None:
                    break
                continue

            d, h = await _dispatch(
                redis, group, response[0][1], handler, stream=stream, redelivered=False
            )
            delivered += d
            handled += h
    finally:
        if owns_connection:
            await redis.aclose()

    return handled


async def run_consumers(
    specs: Sequence[tuple[str, str, Handler]],
    *,
    stop: asyncio.Event | None = None,
) -> None:
    """Run several consumers concurrently, each on its own connection.

    This is the shape `worker-agents` needs: six restaurant agents, six groups,
    six connections. Looping over six groups on one connection with BLOCK 5000
    would add up to 30 seconds of latency to an auction that closes in 30.
    """
    stop = stop or asyncio.Event()
    await asyncio.gather(
        *(
            consume(group, consumer, handler, stop=stop)
            for group, consumer, handler in specs
        )
    )
