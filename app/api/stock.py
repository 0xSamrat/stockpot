"""B6 — an owner declares what is actually in the walk-in.

WHY THIS ENDPOINT EXISTS AT ALL. Square cannot answer it. Square counts what a
restaurant SELLS — retail units of sellable items — and has no concept of a
recipe, so it has never heard of a kilo of paneer. Verified 31 Jul against all
six sandbox accounts: the inventory endpoint returns nothing. MarketMan does
track ingredients, but its API needs partner credentials that take days.

So the honest path is the one a real kitchen already walks: somebody counts the
walk-in and writes it down. This is that, as an API.

A COUNT REPLACES, IT DOES NOT ADD. Every row in one request shares a single
`taken_at`, and `current_stock` reads the latest `taken_at` per item — so
declaring "12kg of paneer" after "20kg of paneer" means twelve, not thirty-two.
Anything else and a nervous double-tap before a demo silently doubles the
kitchen's stock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_restaurant
from app.brain import store as brain_store
from app.db import get_session
from app.models import Item, Restaurant, StockSnapshot

log = structlog.get_logger("app.api.stock")

router = APIRouter(prefix="/stock", tags=["stock"])


class Lot(BaseModel):
    """One lot. The same sku can appear more than once with different expiry
    dates — two deliveries of paneer sitting in the same fridge is the normal
    case, not an edge case, and they spoil on different days."""

    model_config = ConfigDict(extra="forbid")

    sku: str = Field(min_length=1, max_length=64)
    qty: Decimal = Field(ge=0)
    expires_on: date | None = None


class CountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counts: list[Lot] = Field(min_length=1, max_length=200)


@router.post("/count")
async def record_count(
    body: CountRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Declare what is in the walk-in right now.

    Every lot in this request shares one timestamp, so this is a REPLACEMENT of
    the kitchen's stock picture, not an addition to it.
    """
    items = {
        item.sku: item
        for item in (
            await session.execute(select(Item).where(Item.restaurant_id == me.id))
        )
        .scalars()
        .all()
    }

    unknown = sorted({lot.sku for lot in body.counts} - set(items))
    if unknown:
        # Named, not swallowed. A silently ignored sku is a kitchen that thinks
        # it declared its paneer and wonders why nothing was ever listed.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "message": "these skus are not stocked by this restaurant",
                "unknown": unknown,
                "known": sorted(items),
            },
        )

    taken_at = datetime.now(UTC)
    for lot in body.counts:
        session.add(
            StockSnapshot(
                restaurant_id=me.id,
                item_id=items[lot.sku].id,
                qty=lot.qty,
                expires_on=lot.expires_on,
                taken_at=taken_at,
            )
        )
    await session.commit()

    log.info(
        "stock.counted",
        restaurant_id=str(me.id),
        lots=len(body.counts),
        skus=len({lot.sku for lot in body.counts}),
    )
    return {
        "recorded": len(body.counts),
        "taken_at": taken_at.isoformat(),
        "note": "this replaces the previous count for these items",
        "stock": await _positions(session, me.id),
    }


@router.get("")
async def my_stock(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """What we believe is in this kitchen, and how long it has left."""
    return {"stock": await _positions(session, me.id)}


async def _positions(session: AsyncSession, restaurant_id: uuid.UUID) -> list[dict]:
    today = datetime.now(UTC).date()
    out = []
    for pos in await brain_store.current_stock(session, restaurant_id):
        out.append(
            {
                "sku": pos.sku,
                "qty": str(pos.qty),
                "unit": pos.unit,
                "expires_on": (
                    pos.earliest_expiry.isoformat() if pos.earliest_expiry else None
                ),
                "days_of_life": (
                    (pos.earliest_expiry - today).days if pos.earliest_expiry else None
                ),
            }
        )
    return out
