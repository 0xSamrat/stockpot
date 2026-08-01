"""Request and response shapes for the exchange API.

Money is an integer in minor units. Quantities are Decimal and serialise as
strings — JSON floats would silently turn 12.5kg into 12.499999999999998.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.exchange.bidding import ListingKind


class CreateListingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Optional and advisory only. Identity comes from the API key; if this is
    # present and disagrees, the request is refused rather than silently
    # acting as the authenticated restaurant.
    restaurant_id: str | None = None
    kind: ListingKind
    item_id: str
    qty: Decimal = Field(gt=0)
    unit: str = "kg"
    # SURPLUS: floor (reserve). SHORTAGE: ceiling (walk-away == mandate cap).
    reserve_minor: int = Field(gt=0)
    currency: str | None = None
    closes_in_seconds: int = Field(default=30, ge=1, le=86_400)


class PlaceBidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Advisory only — see CreateListingRequest.
    restaurant_id: str | None = None
    price_minor: int = Field(gt=0)
    qty: Decimal = Field(gt=0)
    currency: str | None = None


class BidResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bid_id: str
    listing_id: str
    restaurant_id: str
    price_minor: int
    currency: str
    qty: Decimal
    status: str
    created_at: datetime


class ListingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    listing_id: str
    restaurant_id: str
    kind: str
    item_id: str
    qty: Decimal
    unit: str
    currency: str
    status: str
    closes_at: datetime
    winner_bid_id: str | None = None
    # Present only for SURPLUS. A SHORTAGE reserve is the buyer's walk-away
    # price: publishing it would let every seller bid one unit under it.
    reserve_minor: int | None = None


class ClearingResponse(BaseModel):
    listing_id: str
    status: str
    winner_bid_id: str | None
    winning_price_minor: int | None
    reason: str
