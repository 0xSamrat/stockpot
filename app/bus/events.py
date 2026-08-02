"""Event types on `market.events`.

Payloads mirror docs/01-ARCHITECTURE.md. Two rules:

1. Events are FACTS, not commands. `bid.placed`, not `place_bid`.
2. A SHORTAGE listing's `reserve_minor` is the buyer's walk-away price and is
   NEVER published. `ListingPublished` therefore has no reserve field at all —
   the omission is deliberate, not an oversight. See app/models/exchange.py.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

STREAM = "market.events"


class EventType(StrEnum):
    LISTING_PUBLISHED = "listing.published"
    BID_PLACED = "bid.placed"
    LISTING_CLOSED = "listing.closed"
    DELIVERY_ENROUTE = "delivery.enroute"
    DELIVERY_CONFIRMED = "delivery.confirmed"
    SETTLEMENT_CHARGED = "settlement.charged"


class Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ListingPublished(Event):
    listing_id: str
    kind: str  # SURPLUS | SHORTAGE
    restaurant_id: str
    item_sku: str
    item_name: str
    qty: Decimal
    unit: str
    closes_at: datetime
    # NOTE: no reserve_minor. Publishing a SHORTAGE ceiling would let every
    # seller bid one unit under it.


class BidPlaced(Event):
    listing_id: str
    bid_id: str
    restaurant_id: str
    price_minor: int
    currency: str
    qty: Decimal


class ListingClosed(Event):
    listing_id: str
    winner_bid_id: str | None
    # ⚠️ WHO won, not just which bid. The market screen had the price and a bid
    # id — nothing it could turn into a name — so a closed auction read "won at
    # ₹1,458.86" with no idea by whom, three rows under a bid that named the
    # kitchen. The id is not private: the same screen already names every
    # bidder as they arrive.
    winner_restaurant_id: str | None = None
    winning_price_minor: int | None
    reason: str  # cleared | no_bids | cancelled


class DeliveryEnroute(Event):
    listing_id: str
    delivery_id: str
    window_closes_at: datetime


class DeliveryConfirmed(Event):
    listing_id: str
    delivery_id: str
    accepted_qty: Decimal
    outcome: str  # accepted | partial | rejected


class SettlementCharged(Event):
    listing_id: str
    charge_id: str
    amount_minor: int
    currency: str


EVENT_MODELS: dict[EventType, type[Event]] = {
    EventType.LISTING_PUBLISHED: ListingPublished,
    EventType.BID_PLACED: BidPlaced,
    EventType.LISTING_CLOSED: ListingClosed,
    EventType.DELIVERY_ENROUTE: DeliveryEnroute,
    EventType.DELIVERY_CONFIRMED: DeliveryConfirmed,
    EventType.SETTLEMENT_CHARGED: SettlementCharged,
}
