"""P4-04 (timer wheel) and P4-05 (no-bid path), against real Postgres and Redis.

P4-04 acceptance: a listing with a 30s window closes automatically; killing and
restarting the scheduler still closes it.
P4-05 acceptance: a listing with zero bids reaches `expired`, not stuck.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.exchange import service, timers
from app.exchange.bidding import ListingKind
from app.exchange.state import ListingStatus

D = Decimal


@pytest.fixture
async def wheel(redis):
    """An isolated timer key per test."""
    key = f"test:auction:close:{uuid.uuid4().hex[:8]}"
    try:
        yield key
    finally:
        await redis.delete(key)


# ==========================================================================
# P4-04 — the timer wheel itself
# ==========================================================================


async def test_due_deadlines_are_claimed_and_overdue_ones_are_not_missed(redis, wheel):
    now = datetime.now(UTC)
    await timers.schedule(redis, wheel, "past", now - timedelta(seconds=5))
    await timers.schedule(redis, wheel, "now", now)
    await timers.schedule(redis, wheel, "future", now + timedelta(seconds=60))

    due = await timers.pop_due(redis, wheel, now=now)

    assert set(due) == {"past", "now"}
    assert [m for m, _ in await timers.peek(redis, wheel)] == ["future"]


async def test_a_deadline_is_handed_to_exactly_one_caller(redis, wheel):
    """The reason pop_due is a Lua script. ZRANGEBYSCORE-then-ZREM is not
    atomic, and P11-06 restarts the scheduler mid-auction on purpose — two
    overlapping schedulers must not both close the same auction."""
    now = datetime.now(UTC)
    await timers.schedule(redis, wheel, "L1", now - timedelta(seconds=1))

    first = await timers.pop_due(redis, wheel, now=now)
    second = await timers.pop_due(redis, wheel, now=now)

    assert first == ["L1"]
    assert second == []


async def test_rescheduling_moves_the_deadline_instead_of_duplicating(redis, wheel):
    now = datetime.now(UTC)
    await timers.schedule(redis, wheel, "L1", now + timedelta(seconds=10))
    await timers.schedule(redis, wheel, "L1", now + timedelta(seconds=600))

    assert len(await timers.peek(redis, wheel)) == 1
    assert await timers.pop_due(redis, wheel, now=now + timedelta(seconds=30)) == []


async def test_cancelling_removes_a_deadline(redis, wheel):
    now = datetime.now(UTC)
    await timers.schedule(redis, wheel, "L1", now)
    assert await timers.cancel(redis, wheel, "L1") is True
    assert await timers.pop_due(redis, wheel, now=now) == []


async def test_naive_datetimes_are_refused(redis, wheel):
    """Every timestamp in this project is UTC-aware. A naive one here would
    silently close auctions at the wrong moment."""
    with pytest.raises(ValueError, match="timezone-aware"):
        await timers.schedule(redis, wheel, "L1", datetime(2026, 8, 1, 12, 0))


# ==========================================================================
# P4-04 — end to end through the scheduler tick
# ==========================================================================


async def test_a_listing_closes_automatically_when_its_window_expires(
    db_session, redis, seeded
):
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=30,
    )
    await service.place_bid(
        db_session,
        redis,
        listing_id=listing.id,
        restaurant_id=seeded["buyer"].id,
        price_minor=130_000,
        currency="INR",
        qty=seeded["qty"],
    )

    # Nothing OF OURS is due yet. Deliberately not asserting the whole batch
    # is empty: `auction:close` is a single shared key, so a seeded market or
    # another test can legitimately have listings due at the same moment.
    assert str(listing.id) not in await service.close_due_listings(db_session, redis)
    await db_session.refresh(listing)
    assert listing.status == ListingStatus.OPEN

    # Jump past the close time rather than sleeping 30 seconds.
    later = datetime.now(UTC) + timedelta(seconds=31)
    closed = await service.close_due_listings(db_session, redis, now=later)

    assert str(listing.id) in closed
    await db_session.refresh(listing)
    assert listing.status == ListingStatus.CLOSED
    assert listing.winner_bid_id is not None


async def test_restarting_the_scheduler_still_closes_the_auction(
    db_session, redis, seeded
):
    """P4-04's second half, and the P11-06 drill. The deadline lives in Redis,
    so a scheduler that dies before ticking loses nothing — a fresh one picks
    the listing up."""
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )

    # "Kill" the scheduler here: nothing ticks. The deadline survives in Redis.
    pending = [m for m, _ in await timers.peek(redis, timers.AUCTION_CLOSE)]
    assert str(listing.id) in pending

    # "Restart" it: a fresh tick resolves the listing.
    later = datetime.now(UTC) + timedelta(seconds=5)
    assert str(listing.id) in await service.close_due_listings(
        db_session, redis, now=later
    )
    await db_session.refresh(listing)
    assert listing.status == ListingStatus.EXPIRED


async def test_closing_twice_is_harmless(db_session, redis, seeded):
    """A redelivered message or an overlapping restart can reach close_listing
    twice. It must not raise, and must not change the outcome."""
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    await service.close_listing(db_session, redis, listing_id=listing.id)
    again = await service.close_listing(db_session, redis, listing_id=listing.id)
    assert again.status == ListingStatus.EXPIRED


async def test_closing_twice_is_harmless_when_the_auction_HAD_a_winner(
    db_session, redis, seeded
):
    """Regression. The no-bid case above passed while this one 500'd.

    The first close moves every live bid to won/lost. A second close that
    re-clears therefore finds NO live bids, concludes "expired", and attempts
    an illegal closed -> expired transition. Guarding on the transition alone
    is not enough — a resolved auction must not be re-cleared at all.

    Found by the P4-06 curl run, not by the service tests.
    """
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    await service.place_bid(
        db_session,
        redis,
        listing_id=listing.id,
        restaurant_id=seeded["buyer"].id,
        price_minor=130_000,
        currency="INR",
        qty=seeded["qty"],
    )

    first = await service.close_listing(db_session, redis, listing_id=listing.id)
    assert first.status == ListingStatus.CLOSED
    winner = first.winner_bid_id
    assert winner is not None

    second = await service.close_listing(db_session, redis, listing_id=listing.id)
    assert second.status == ListingStatus.CLOSED
    assert second.winner_bid_id == winner  # the winner must not change


# ==========================================================================
# P4-05 — the no-bid path
# ==========================================================================


async def test_a_listing_with_no_bids_expires_rather_than_getting_stuck(
    db_session, redis, seeded
):
    """A listing stuck on `open` is an auction that never resolves, which on
    stage looks exactly like a hung app."""
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    result = await service.close_listing(db_session, redis, listing_id=listing.id)

    assert result.status == ListingStatus.EXPIRED
    assert result.winner_bid_id is None


async def test_a_listing_whose_only_bids_are_ineligible_also_expires(
    db_session, redis, seeded
):
    """Bids below a surplus reserve cannot win, so this clears to nothing —
    but it must still resolve."""
    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    # Force an under-reserve bid past validation, straight into the table.
    from app.models import Bid

    db_session.add(
        Bid(
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=50_000,
            currency="INR",
            qty=seeded["qty"],
            status="live",
        )
    )
    await db_session.flush()

    result = await service.close_listing(db_session, redis, listing_id=listing.id)
    assert result.status == ListingStatus.EXPIRED
    assert result.winner_bid_id is None


# ==========================================================================
# Service-level bidding
# ==========================================================================


async def test_raising_a_bid_supersedes_the_old_one_and_keeps_the_history(
    db_session, redis, seeded
):
    """The partial unique index allows one live bid per restaurant; the old row
    stays as `superseded`. Overwriting it would destroy the audit trail and
    flatten the bid ladder the demo shows."""
    from sqlalchemy import select

    from app.models import Bid

    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
    )
    for price in (110_000, 120_000, 130_000):
        await service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=price,
            currency="INR",
            qty=seeded["qty"],
        )

    rows = (
        (await db_session.execute(select(Bid).where(Bid.listing_id == listing.id)))
        .scalars()
        .all()
    )
    assert len(rows) == 3
    assert sum(1 for r in rows if r.status == "live") == 1
    assert max(r.price_minor for r in rows if r.status == "live") == 130_000


async def test_bidding_on_your_own_listing_is_refused_at_the_service_layer(
    db_session, redis, seeded
):
    from app.exchange.bidding import Rejection

    listing = await service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
    )
    with pytest.raises(service.BidRejected) as exc:
        await service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["seller"].id,
            price_minor=130_000,
            currency="INR",
            qty=seeded["qty"],
        )
    assert exc.value.rejection is Rejection.OWN_LISTING


# ==========================================================================
# Cost. An idle scheduler that polls every second is a bill, not a feature.
# ==========================================================================


async def test_an_empty_wheel_reports_nothing_due(redis):
    """With nothing scheduled the loop must be free to doze. Polling an empty
    wheel once a second costs ~2.6M Redis commands a month and learns nothing
    2.6M times."""
    from app.exchange import timers

    await redis.delete(timers.AUCTION_CLOSE)
    assert await timers.seconds_until_next(redis, timers.AUCTION_CLOSE) is None


async def test_it_reports_how_long_until_the_next_auction(redis):
    """Sleeping until the deadline beats waking up to look for it — cheaper
    AND more punctual than any fixed tick."""
    from datetime import UTC, datetime, timedelta

    from app.exchange import timers

    await redis.delete(timers.AUCTION_CLOSE)
    now = datetime.now(UTC)
    await timers.schedule(
        redis, timers.AUCTION_CLOSE, "far", now + timedelta(seconds=90)
    )
    await timers.schedule(
        redis, timers.AUCTION_CLOSE, "soon", now + timedelta(seconds=20)
    )

    due_in = await timers.seconds_until_next(redis, timers.AUCTION_CLOSE, now=now)

    assert due_in is not None
    # The SOONEST, not the first written.
    assert 19 <= due_in <= 21


async def test_an_overdue_timer_reports_negative_so_we_tick_now(redis):
    from datetime import UTC, datetime, timedelta

    from app.exchange import timers

    await redis.delete(timers.AUCTION_CLOSE)
    now = datetime.now(UTC)
    await timers.schedule(
        redis, timers.AUCTION_CLOSE, "late", now - timedelta(seconds=5)
    )

    due_in = await timers.seconds_until_next(redis, timers.AUCTION_CLOSE, now=now)
    assert due_in is not None and due_in < 0
