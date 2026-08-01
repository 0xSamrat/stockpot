"""P1-04 acceptance: publish 3 events, kill the consumer after 1, restart,
receive the remaining 2.

Written against the real Redis in docker-compose, not a mock. A mocked bus
would happily pass while the real one silently dropped a bid on stage.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.bus import (
    Envelope,
    EventType,
    ListingPublished,
    consume,
    ensure_group,
    publish,
)
from app.bus.stream import _dispatch  # noqa: F401  (kept importable for future tests)


def _listing(n: int) -> ListingPublished:
    return ListingPublished(
        listing_id=f"listing-{n}",
        kind="SURPLUS",
        restaurant_id="r1",
        item_sku=f"sku-{n}",
        item_name=f"Item {n}",
        qty=Decimal("5.000"),
        unit="kg",
        closes_at=datetime.now(UTC) + timedelta(seconds=30),
    )


async def test_publish_and_consume_roundtrip(redis, stream_name):
    group = "agent:r1"
    await ensure_group(redis, group, stream=stream_name)
    await publish(redis, EventType.LISTING_PUBLISHED, _listing(1), stream=stream_name)

    seen: list[Envelope] = []

    async def handler(env: Envelope) -> None:
        seen.append(env)

    handled = await consume(
        group,
        "consumer-a",
        handler,
        redis=redis,
        stream=stream_name,
        block_ms=200,
        max_messages=1,
    )

    assert handled == 1
    assert len(seen) == 1
    assert seen[0].event_type == EventType.LISTING_PUBLISHED
    assert isinstance(seen[0].event, ListingPublished)
    assert seen[0].event.listing_id == "listing-1"
    assert seen[0].event.qty == Decimal("5.000")


async def test_consumer_restart_receives_remaining_events(redis, stream_name):
    """The P1-04 acceptance test, exactly as specified."""
    group = "agent:r1"
    await ensure_group(redis, group, stream=stream_name)

    for n in (1, 2, 3):
        await publish(
            redis, EventType.LISTING_PUBLISHED, _listing(n), stream=stream_name
        )

    first_run: list[str] = []

    async def handler_one(env: Envelope) -> None:
        first_run.append(env.event.listing_id)

    # "Kill after 1" — batch=1 so it reads one at a time, max_messages=1 to stop.
    handled_first = await consume(
        group,
        "consumer-a",
        handler_one,
        redis=redis,
        stream=stream_name,
        block_ms=200,
        batch=1,
        max_messages=1,
    )
    assert handled_first == 1
    assert first_run == ["listing-1"]

    # Restart. Same group, same consumer name — as if the process came back.
    second_run: list[str] = []

    async def handler_two(env: Envelope) -> None:
        second_run.append(env.event.listing_id)

    handled_second = await consume(
        group,
        "consumer-a",
        handler_two,
        redis=redis,
        stream=stream_name,
        block_ms=200,
        batch=10,
        max_messages=2,
    )

    assert handled_second == 2
    assert second_run == ["listing-2", "listing-3"]


async def test_unacked_message_is_redelivered_after_handler_raises(redis, stream_name):
    """A handler that raises must NOT ack. The message stays pending and the
    same consumer picks it up again on restart — this is what stops a crash
    mid-bid from silently losing the bid."""
    group = "agent:r2"
    await ensure_group(redis, group, stream=stream_name)
    await publish(redis, EventType.LISTING_PUBLISHED, _listing(9), stream=stream_name)

    async def failing_handler(env: Envelope) -> None:
        raise RuntimeError("handler blew up mid-bid")

    handled = await consume(
        group,
        "consumer-b",
        failing_handler,
        redis=redis,
        stream=stream_name,
        block_ms=200,
        max_messages=1,
    )
    assert handled == 0

    pending = await redis.xpending(stream_name, group)
    assert pending["pending"] == 1

    recovered: list[str] = []

    async def good_handler(env: Envelope) -> None:
        recovered.append(env.event.listing_id)

    handled_again = await consume(
        group,
        "consumer-b",
        good_handler,
        redis=redis,
        stream=stream_name,
        block_ms=200,
        max_messages=1,
    )

    assert handled_again == 1
    assert recovered == ["listing-9"]
    assert recovered and (await redis.xpending(stream_name, group))["pending"] == 0


async def test_shortage_ceiling_is_never_publishable(redis, stream_name):
    """The SHORTAGE walk-away price must not be broadcastable. ListingPublished
    forbids extra fields, so an attempt to attach a reserve is a hard error and
    not a quiet leak that collapses the descending auction."""
    with pytest.raises(ValidationError):
        ListingPublished(
            listing_id="listing-x",
            kind="SHORTAGE",
            restaurant_id="r1",
            item_sku="paneer",
            item_name="Paneer",
            qty=Decimal("15.000"),
            unit="kg",
            closes_at=datetime.now(UTC) + timedelta(seconds=30),
            reserve_minor=140000,  # must be rejected
        )


async def test_two_groups_each_receive_every_event(redis, stream_name):
    """Fan-out: one consumer group per restaurant agent means every agent sees
    every listing. P5-03 depends on this."""
    await ensure_group(redis, "agent:r1", stream=stream_name)
    await ensure_group(redis, "agent:r2", stream=stream_name)
    await publish(redis, EventType.LISTING_PUBLISHED, _listing(7), stream=stream_name)

    async def collect(sink: list[str]):
        async def handler(env: Envelope) -> None:
            sink.append(env.event.listing_id)

        return handler

    r1: list[str] = []
    r2: list[str] = []
    await consume(
        "agent:r1",
        "c1",
        await collect(r1),
        redis=redis,
        stream=stream_name,
        block_ms=200,
        max_messages=1,
    )
    await consume(
        "agent:r2",
        "c2",
        await collect(r2),
        redis=redis,
        stream=stream_name,
        block_ms=200,
        max_messages=1,
    )

    assert r1 == ["listing-7"] == r2
