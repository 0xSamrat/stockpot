"""Database-backed exchange operations.

This module is the only place that turns the pure functions in `state.py`,
`bidding.py` and `clearing.py` into rows and events. The decisions all happen
in those pure modules; this one just persists what they decided and tells the
bus about it.

Still no LLM. Still no randomness. The only impurity is the clock, the
database and Redis — and the clock is injected so tests can control it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.distance import point_for, within_reach
from app.bus import EventType, publish
from app.bus.events import BidPlaced, ListingClosed, ListingPublished
from app.exchange import timers
from app.exchange.bidding import (
    BidView,
    ListingKind,
    ListingView,
    Rejection,
    validate_bid,
)
from app.exchange.clearing import clear
from app.exchange.state import AlreadyInState, ListingStatus, assert_transition
from app.models import Bid, Item, Listing, Restaurant

log = structlog.get_logger("app.exchange.service")

# ⚠️ ONE KEY FOR THE WHOLE MARKET, SHARED WITH app/agents/runner.py.
#
# A market round and an auction close both write to listings and bids, from
# opposite directions, and a round holds its transaction open for as long as
# the agents take to think. Postgres caught the overlap as a deadlock. Both
# sides now take this, so they simply cannot run at the same time.
#
# It lives HERE rather than in app/agents because app/agents already imports
# this module; the other direction would be a cycle.
ROUND_LOCK = 0x5709C40D  # "stockpot round"

DEFAULT_AUCTION_SECONDS = 30


class ExchangeError(Exception):
    """Base class for every exchange refusal."""


class ListingNotFound(ExchangeError):
    def __init__(self, listing_id: str) -> None:
        super().__init__(f"no listing {listing_id}")


class BidRejected(ExchangeError):
    """A bid that broke one of the P4-02 rules. Carries the machine-readable
    rejection so the API can return it and the dashboard can print the reason
    next to the bid."""

    def __init__(self, rejection: Rejection, reason: str) -> None:
        self.rejection = rejection
        self.reason = reason
        super().__init__(reason)


def _to_listing_view(row: Listing) -> ListingView:
    return ListingView(
        listing_id=str(row.id),
        restaurant_id=str(row.restaurant_id),
        kind=ListingKind(row.kind),
        status=ListingStatus(row.status),
        qty=row.qty,
        unit=row.unit,
        reserve_minor=row.reserve_minor,
        currency=row.currency,
        closes_at=row.closes_at,
    )


def _to_bid_view(row: Bid) -> BidView:
    return BidView(
        bid_id=str(row.id),
        listing_id=str(row.listing_id),
        restaurant_id=str(row.restaurant_id),
        price_minor=row.price_minor,
        currency=row.currency,
        qty=row.qty,
        created_at=row.created_at,
    )


async def create_listing(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    restaurant_id: uuid.UUID,
    kind: ListingKind,
    item_id: uuid.UUID,
    qty: Decimal,
    unit: str,
    reserve_minor: int,
    currency: str,
    closes_in_seconds: int = DEFAULT_AUCTION_SECONDS,
    now: datetime | None = None,
) -> Listing:
    """Open an auction and arm its close timer.

    NOTE: for a SHORTAGE, `reserve_minor` is the buyer's walk-away price and
    the Prava mandate cap. It is deliberately absent from the published event —
    see `ListingPublished`.
    """
    now = now or datetime.now(UTC)
    closes_at = now + timedelta(seconds=closes_in_seconds)

    listing = Listing(
        restaurant_id=restaurant_id,
        kind=str(kind),
        item_id=item_id,
        qty=qty,
        unit=unit,
        reserve_minor=reserve_minor,
        currency=currency,
        closes_at=closes_at,
        status=str(ListingStatus.OPEN),
    )
    session.add(listing)
    await session.flush()

    item = await session.get(Item, item_id)
    await session.commit()
    await session.refresh(listing)

    await timers.schedule(redis, timers.AUCTION_CLOSE, str(listing.id), closes_at)
    await publish(
        redis,
        EventType.LISTING_PUBLISHED,
        ListingPublished(
            listing_id=str(listing.id),
            kind=str(kind),
            restaurant_id=str(restaurant_id),
            item_sku=item.sku if item else "",
            item_name=item.name if item else "",
            qty=qty,
            unit=unit,
            closes_at=closes_at,
        ),
    )
    log.info(
        "listing.created",
        listing_id=str(listing.id),
        kind=str(kind),
        closes_at=closes_at,
    )
    return listing


async def place_bid(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    listing_id: uuid.UUID,
    restaurant_id: uuid.UUID,
    price_minor: int,
    currency: str,
    qty: Decimal,
    now: datetime | None = None,
) -> Bid:
    """Validate and record a bid, superseding this restaurant's previous one.

    The old bid is kept as `superseded` rather than overwritten: the audit
    trail is a product feature, and an ascending auction where you cannot see
    the ladder is not much of a demo.
    """
    now = now or datetime.now(UTC)

    listing = await session.get(Listing, listing_id, with_for_update=True)
    if listing is None:
        raise ListingNotFound(str(listing_id))

    existing = (
        await session.execute(
            select(Bid).where(
                Bid.listing_id == listing_id,
                Bid.restaurant_id == restaurant_id,
                Bid.status == "live",
            )
        )
    ).scalar_one_or_none()

    candidate = BidView(
        bid_id="pending",
        listing_id=str(listing_id),
        restaurant_id=str(restaurant_id),
        price_minor=price_minor,
        currency=currency,
        qty=qty,
        created_at=now,
    )
    # ⚠️ DISTANCE IS WORKED OUT HERE, NOT IN validate_bid.
    #
    # That function is pure and total by design — views in, verdict out, no
    # database, never raises. Distance needs both restaurants' coordinates, so
    # the lookup belongs on this side of the line and only the answer crosses.
    in_range, range_note = await _delivery_reach(
        session, listing=listing, bidder_id=restaurant_id
    )

    verdict = validate_bid(
        _to_listing_view(listing),
        candidate,
        now=now,
        existing_live_bid=_to_bid_view(existing) if existing else None,
        within_delivery_range=in_range,
        range_note=range_note,
    )
    if not verdict.ok:
        assert verdict.rejection is not None
        log.info(
            "bid.rejected",
            listing_id=str(listing_id),
            restaurant_id=str(restaurant_id),
            rejection=str(verdict.rejection),
        )
        raise BidRejected(verdict.rejection, verdict.reason)

    if existing is not None:
        existing.status = "superseded"

    bid = Bid(
        listing_id=listing_id,
        restaurant_id=restaurant_id,
        price_minor=price_minor,
        currency=currency,
        qty=qty,
        status="live",
    )
    session.add(bid)
    await session.commit()
    await session.refresh(bid)

    await publish(
        redis,
        EventType.BID_PLACED,
        BidPlaced(
            listing_id=str(listing_id),
            bid_id=str(bid.id),
            restaurant_id=str(restaurant_id),
            price_minor=price_minor,
            currency=currency,
            qty=qty,
        ),
    )
    log.info("bid.placed", listing_id=str(listing_id), bid_id=str(bid.id))
    return bid


async def close_listing(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    listing_id: uuid.UUID,
) -> Listing:
    """Clear the auction and mark the winner. Idempotent by design.

    P4-05, the no-bid path: a listing with no eligible bids goes to `expired`,
    not `closed`, and certainly not stuck on `open`. A stuck listing is an
    auction that never resolves, which on stage looks like a hung app.

    Safe to call twice. The scheduler's timer wheel hands each listing to
    exactly one caller, but a redelivered message or a restart can still get
    here twice, so `AlreadyInState` is swallowed and the existing row returned.
    """
    listing = await session.get(Listing, listing_id, with_for_update=True)
    if listing is None:
        raise ListingNotFound(str(listing_id))

    # Bail out BEFORE re-clearing. A second close must not recompute the
    # winner, because the first close already moved every live bid to won/lost
    # — so a re-clear would find no live bids, conclude "expired", and try an
    # illegal closed -> expired transition. Guarding only on the transition is
    # not enough; the auction is resolved, so there is nothing to redo.
    if ListingStatus(listing.status) is not ListingStatus.OPEN:
        log.info(
            "listing.close_ignored",
            listing_id=str(listing_id),
            already=listing.status,
        )
        return listing

    bids = list(
        (
            await session.execute(
                select(Bid).where(Bid.listing_id == listing_id, Bid.status == "live")
            )
        ).scalars()
    )

    result = clear(_to_listing_view(listing), [_to_bid_view(b) for b in bids])
    target = ListingStatus.CLOSED if result.cleared else ListingStatus.EXPIRED

    try:
        assert_transition(ListingStatus(listing.status), target)
    except AlreadyInState:
        log.info("listing.close_ignored", listing_id=str(listing_id), already=target)
        return listing

    by_id = {str(b.id): b for b in bids}
    if result.winner is not None:
        for b in bids:
            b.status = "won" if str(b.id) == result.winner.bid_id else "lost"
        listing.winner_bid_id = by_id[result.winner.bid_id].id
    else:
        for b in bids:
            b.status = "lost"

    listing.status = str(target)

    # Issue the delivery code the instant a winner exists.
    #
    # docs/00-SPEC.md sends this over iMessage. Linq is not built, and whether
    # it can even RECEIVE replies is still unanswered — so the code appears on
    # the buyer's screen instead. The security property is unchanged: it is
    # still a secret only the buyer holds, and the seller still has to be told
    # it face to face.
    code: str | None = None
    if result.winner is not None:
        from app.delivery.service import issue_code

        code = await issue_code(session, listing_id=listing_id)

    await session.commit()
    await session.refresh(listing)

    # ⚠️ AFTER the commit, and outside the exchange's own logic.
    #
    # TIER 1 rule 2 keeps `app/exchange/` deterministic and offline. This is a
    # deliberate, single, fire-and-forget hand-off to the notifier, which
    # cannot raise — see app/notify/service.py. Sending BEFORE the commit
    # would let us text somebody about a trade that then failed to save.
    if result.winner is not None and code is not None:
        await _tell_the_humans(session, listing, code)

    await timers.cancel(redis, timers.AUCTION_CLOSE, str(listing_id))
    await publish(
        redis,
        EventType.LISTING_CLOSED,
        ListingClosed(
            listing_id=str(listing_id),
            winner_bid_id=result.winner.bid_id if result.winner else None,
            winner_restaurant_id=(
                result.winner.restaurant_id if result.winner else None
            ),
            winning_price_minor=result.winning_price_minor,
            reason=result.reason,
        ),
    )
    log.info(
        "listing.closed",
        listing_id=str(listing_id),
        status=str(target),
        reason=result.reason,
        winning_price_minor=result.winning_price_minor,
    )
    return listing


async def _tell_the_humans(session: AsyncSession, listing: Listing, code: str) -> None:
    """② the code to the buyer, ③ "sold" to the seller.

    ⚠️ `code` is the plaintext, alive for this one call. It is never stored,
    never logged and never returned again — only its keyed digest is kept.

    Never raises. Messaging is a nicety on top of a market that must run
    without it, so a Linq outage costs a text, not a trade.
    """
    try:
        from app.notify import send_delivery_code, send_sold

        winner = await session.get(Bid, listing.winner_bid_id)
        if winner is None:
            return
        # SURPLUS: poster sells, winner buys. SHORTAGE: the other way round.
        if listing.kind == "SURPLUS":
            seller_id, buyer_id = listing.restaurant_id, winner.restaurant_id
        else:
            seller_id, buyer_id = winner.restaurant_id, listing.restaurant_id

        item = await session.get(Item, listing.item_id)
        seller = await session.get(Restaurant, seller_id)
        buyer = await session.get(Restaurant, buyer_id)
        item_name = item.name if item else "your order"

        await send_delivery_code(
            session,
            buyer_id=buyer_id,
            listing_id=listing.id,
            code=code,
            qty=str(listing.qty),
            unit=listing.unit,
            item_name=item_name,
            seller_name=seller.name if seller else "the seller",
        )
        await send_sold(
            session,
            seller_id=seller_id,
            listing_id=listing.id,
            item_name=item_name,
            qty=str(listing.qty),
            unit=listing.unit,
            price_minor=winner.price_minor,
            currency=listing.currency,
            buyer_name=buyer.name if buyer else "another kitchen",
        )
        await session.commit()
    except Exception:  # noqa: BLE001 - a text must never break a cleared auction
        log.exception("listing.notify_failed", listing_id=str(listing.id))


async def close_due_listings(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    now: datetime | None = None,
    limit: int = 100,
) -> list[str]:
    """One scheduler tick. Returns the listing ids it resolved.

    ⚠️ IT DELIBERATELY DOES NOT TAKE `ROUND_LOCK`.

    Closing an auction and running a market round do contend — both write
    listings and bids — and taking the round lock here looked like the tidy
    fix. It is not: a round holds that lock for as long as the agents take to
    think, the judge endpoint waits on the same lock, and the three of them
    queue behind each other until an ask that should take thirty seconds never
    returns at all. Measured, on 4 Aug: the ask screen hung past two minutes.

    A deadlock between a close and a round is caught by Postgres, logged as
    `scheduler.close_failed`, and retried on the next tick a second later. A
    hung request is not recoverable and the person is watching it. The noisier
    failure is the better one here.
    """
    due = await timers.pop_due(redis, timers.AUCTION_CLOSE, now=now, limit=limit)
    closed: list[str] = []
    for listing_id in due:
        try:
            await close_listing(session, redis, listing_id=uuid.UUID(listing_id))
            closed.append(listing_id)
        except ListingNotFound:
            # The timer outlived the listing — almost always a re-seed between
            # demo takes. Not an error, and it must not spam the log on every
            # tick forever. It has already been popped, so it is gone now.
            log.info("scheduler.stale_timer_dropped", listing_id=listing_id)
        except Exception:
            # One bad listing must never stop the tick — the other auctions in
            # this batch still need to close.
            log.exception("scheduler.close_failed", listing_id=listing_id)
    return closed


async def _delivery_reach(
    session: AsyncSession,
    *,
    listing: Listing,
    bidder_id: uuid.UUID,
) -> tuple[bool, str]:
    """Can these two actually get the food from one to the other?

    ⚠️ WHICH SIDE IS WHICH DEPENDS ON THE AUCTION. Getting it backwards would
    apply the wrong kitchen's radius and nobody would ever notice:

        SURPLUS    the poster is SELLING, so the bidder is the BUYER
        SHORTAGE   the poster is BUYING,  so the bidder is the SELLER

    An unknown location lets the bid through and says so — every kitchen had
    an empty location the day this shipped, and refusing would have emptied
    the market.
    """
    poster = await session.get(Restaurant, listing.restaurant_id)
    bidder = await session.get(Restaurant, bidder_id)
    if poster is None or bidder is None:
        return True, ""

    if ListingKind(listing.kind) is ListingKind.SURPLUS:
        seller, buyer = poster, bidder
    else:
        seller, buyer = bidder, poster

    item = await session.get(Item, listing.item_id)

    allowed, _, note = within_reach(
        seller=point_for(seller.lat, seller.lng),
        buyer=point_for(buyer.lat, buyer.lng),
        seller_deliver_radius_m=seller.deliver_radius_m,
        buyer_accept_radius_m=buyer.accept_radius_m,
        days_of_life=item.shelf_life_days if item else None,
    )
    return allowed, note
