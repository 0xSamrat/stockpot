"""Live market feed over Server-Sent Events.

⚠️ THE DESIGN TRAP, flagged in the day-one review and worth repeating here.

The obvious implementation is "one Redis consumer group per browser". It is
WRONG. A consumer group hands each message to exactly ONE member, so two
browsers watching the same demo would each see roughly half the bids. It would
look like a flaky market rather than a bug, and P10-01's acceptance test — two
browsers show the same event within a second — would fail.

So: ONE consumer reads `market.events` inside the API process and fans each
message out to every connected browser in memory.

    redis stream ──▶ one reader ──▶ [queue, queue, queue] ──▶ browsers

Each browser gets its own bounded queue. A slow or hung browser fills its queue
and gets dropped rather than backing up the reader for everybody else.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import structlog

from app.bus import STREAM, Envelope, make_redis
from app.config import get_settings

log = structlog.get_logger("app.api.events")

# One slow browser must never stall the market for everyone else.
QUEUE_SIZE = 100
# Replayed to a browser the moment it connects, so a judge who arrives
# mid-auction sees context instead of a blank screen.
BACKLOG_SIZE = 50


# How often to check whether a browser has turned up, when none has. Local
# only — no Redis command is issued.
IDLE_RECHECK_SECONDS = 1.0


class Broadcaster:
    """Fans one Redis stream out to many browsers."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._backlog: list[str] = []
        self._task: asyncio.Task | None = None
        self._redis = None

    # -- lifecycle ------------------------------------------------------

    async def start(self) -> None:
        if self._task is not None:
            return
        self._redis = make_redis()
        self._task = asyncio.create_task(self._pump())
        log.info("events.broadcaster_started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        log.info("events.broadcaster_stopped")

    # -- the single reader ----------------------------------------------

    async def _pump(self) -> None:
        """Read the stream forever and hand each message to every browser.

        Starts from `$` (new messages only) — a browser opening the dashboard
        wants the market as it is now, not a replay of everything since boot.

        ⚠️ NO SUBSCRIBERS, NO READS. On a hosted Redis every XREAD is billed,
        and a dashboard nobody has open was quietly costing a command every
        five seconds forever — around 518,000 a month to fan out to an empty
        room. When nobody is watching this loop idles locally instead, at zero
        Redis cost, and picks up again the moment a browser connects. Nothing
        is missed: it reads from `$`, so a new viewer starts from now anyway.
        """
        last_id = "$"
        while True:
            try:
                if not self._subscribers:
                    # Local sleep. Costs nothing, and a browser connecting is
                    # noticed within this interval.
                    await asyncio.sleep(IDLE_RECHECK_SECONDS)
                    continue

                response = await self._redis.xread(
                    {STREAM: last_id}, count=20, block=get_settings().sse_block_ms
                )
                if not response:
                    # Keep the connection warm through quiet spells, or
                    # proxies and browsers give up on an idle stream.
                    self._fanout(_sse("heartbeat", {"at": _now()}))
                    continue
                for _stream, entries in response:
                    for message_id, fields in entries:
                        last_id = message_id
                        self._fanout(_sse_from_fields(message_id, fields))
            except asyncio.CancelledError:
                raise
            except Exception:
                # A dead feed means a frozen dashboard mid-demo. Log, breathe,
                # carry on.
                log.exception("events.pump_failed")
                await asyncio.sleep(1)

    def _fanout(self, payload: str) -> None:
        if not payload.startswith("event: heartbeat"):
            self._backlog.append(payload)
            del self._backlog[:-BACKLOG_SIZE]

        for queue in list(self._subscribers):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                # This browser is not keeping up. Drop it rather than let it
                # slow the market down for everyone.
                self._subscribers.discard(queue)
                log.warning("events.subscriber_dropped_slow")

    # -- browsers --------------------------------------------------------

    async def subscribe(self) -> AsyncIterator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.add(queue)
        log.info("events.subscribed", subscribers=len(self._subscribers))
        try:
            yield _sse("connected", {"at": _now(), "backlog": len(self._backlog)})
            for past in self._backlog:
                yield past
            while True:
                yield await queue.get()
        finally:
            self._subscribers.discard(queue)
            log.info("events.unsubscribed", subscribers=len(self._subscribers))

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish_local(self, event_type: str, data: dict) -> None:
        """Push something that did not come off the bus — progress notes,
        judge-mode narration, anything the screen should show."""
        self._fanout(_sse(event_type, data))


broadcaster = Broadcaster()


# -- SSE wire format ------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sse(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


def _sse_from_fields(message_id: str, fields: dict) -> str:
    event_type = fields.get("type", "unknown")
    try:
        payload = json.loads(fields.get("data", "{}"))
    except ValueError:
        payload = {}
    payload["_id"] = message_id
    payload["_at"] = _now()
    return _sse(event_type, payload)


def envelope_to_sse(envelope: Envelope) -> str:
    return _sse(envelope.event_type, {**envelope.payload, "_id": envelope.message_id})
