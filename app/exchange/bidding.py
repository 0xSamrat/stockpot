"""P4-02 — bid validation.

Pure. Every rule returns a typed rejection rather than a bare bool, because
the dashboard shows the reason next to the bid and "invalid" is not a reason.

The rule that is easy to get backwards, and expensive when you do:

    SURPLUS   reserve_minor is a FLOOR    — a bid must be >= it
    SHORTAGE  reserve_minor is a CEILING  — a bid must be <= it

One column, two opposite meanings, decided by `kind`. See
app/models/exchange.py.

A SHORTAGE ceiling is the buyer's walk-away price and is never published, so
a seller's agent cannot see it. It is enforced here, server side, on the way
in — not by trusting agents to respect a number they were never told.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from app.exchange.state import ListingStatus


class ListingKind(StrEnum):
    SURPLUS = "SURPLUS"
    SHORTAGE = "SHORTAGE"


class Rejection(StrEnum):
    LISTING_NOT_OPEN = "listing_not_open"
    WINDOW_CLOSED = "window_closed"
    OWN_LISTING = "own_listing"
    BELOW_RESERVE = "below_reserve"
    ABOVE_CAP = "above_cap"
    NON_POSITIVE_PRICE = "non_positive_price"
    NON_POSITIVE_QTY = "non_positive_qty"
    QTY_EXCEEDS_LISTING = "qty_exceeds_listing"
    CURRENCY_MISMATCH = "currency_mismatch"
    NOT_AN_IMPROVEMENT = "not_an_improvement"


REASONS: dict[Rejection, str] = {
    Rejection.LISTING_NOT_OPEN: "this listing is not open for bids",
    Rejection.WINDOW_CLOSED: "the bidding window has closed",
    Rejection.OWN_LISTING: "you cannot bid on your own listing",
    Rejection.BELOW_RESERVE: "bid is below the seller's reserve price",
    Rejection.ABOVE_CAP: "bid is above the buyer's authorised limit",
    Rejection.NON_POSITIVE_PRICE: "price must be greater than zero",
    Rejection.NON_POSITIVE_QTY: "quantity must be greater than zero",
    Rejection.QTY_EXCEEDS_LISTING: "quantity is more than the listing offers",
    Rejection.CURRENCY_MISMATCH: "bid currency does not match the listing",
    Rejection.NOT_AN_IMPROVEMENT: "your live bid is already at least this good",
}


@dataclass(frozen=True, slots=True)
class ListingView:
    """Just enough of a listing to validate a bid against it."""

    listing_id: str
    restaurant_id: str
    kind: ListingKind
    status: ListingStatus
    qty: Decimal
    unit: str
    reserve_minor: int
    currency: str
    closes_at: datetime


@dataclass(frozen=True, slots=True)
class BidView:
    bid_id: str
    listing_id: str
    restaurant_id: str
    price_minor: int
    currency: str
    qty: Decimal
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Validation:
    ok: bool
    rejection: Rejection | None = None

    @property
    def reason(self) -> str:
        return REASONS[self.rejection] if self.rejection else ""


OK = Validation(True)


def _fail(r: Rejection) -> Validation:
    return Validation(False, r)


def validate_bid(
    listing: ListingView,
    bid: BidView,
    *,
    now: datetime,
    existing_live_bid: BidView | None = None,
) -> Validation:
    """Check one bid against one listing.

    `existing_live_bid` is this restaurant's current live bid, if any. A
    replacement must improve on it — in the direction the auction runs. Without
    this rule a restaurant could quietly walk its own bid backwards after
    seeing the competition.
    """
    if listing.status is not ListingStatus.OPEN:
        return _fail(Rejection.LISTING_NOT_OPEN)

    if now >= listing.closes_at:
        return _fail(Rejection.WINDOW_CLOSED)

    if bid.restaurant_id == listing.restaurant_id:
        return _fail(Rejection.OWN_LISTING)

    if bid.currency != listing.currency:
        return _fail(Rejection.CURRENCY_MISMATCH)

    if bid.price_minor <= 0:
        return _fail(Rejection.NON_POSITIVE_PRICE)

    if bid.qty <= 0:
        return _fail(Rejection.NON_POSITIVE_QTY)

    if bid.qty > listing.qty:
        return _fail(Rejection.QTY_EXCEEDS_LISTING)

    # The direction-dependent rule. Get this backwards and the market quietly
    # clears at the wrong end.
    if listing.kind is ListingKind.SURPLUS:
        if bid.price_minor < listing.reserve_minor:
            return _fail(Rejection.BELOW_RESERVE)
    elif bid.price_minor > listing.reserve_minor:
        return _fail(Rejection.ABOVE_CAP)

    if existing_live_bid is not None and not _improves(
        listing.kind, bid.price_minor, existing_live_bid.price_minor
    ):
        return _fail(Rejection.NOT_AN_IMPROVEMENT)

    return OK


def _improves(kind: ListingKind, new_price: int, old_price: int) -> bool:
    """SURPLUS ascends (higher is better), SHORTAGE descends (lower is)."""
    if kind is ListingKind.SURPLUS:
        return new_price > old_price
    return new_price < old_price
