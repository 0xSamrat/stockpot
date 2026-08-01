"""THE MISSING LINK — turn signals into listings.

Found on 31 Jul by asking a simple question: has the whole chain ever run end
to end? It had not. The brain wrote `signals` rows and NOTHING read them. Every
listing in every test was created by hand.

    brain tick  ->  signals  ->  [ NOTHING ]  ->  listings

Both halves were well tested and the join between them did not exist. That is
the classic integration gap: every part works, the product does not.

`signals.consumed_at` was in the schema from day one for exactly this, and had
never been set by anything.

Pricing is deterministic (`app/brain/pricing.py`), so what gets listed and at
what reserve is reproducible — no model involved in publishing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

import redis.asyncio as aioredis
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.parcels import ParcelPlan, plan_parcels
from app.brain.pricing import (
    ReferencePrices,
    default_reference_prices,
    shortage_walkaway_minor,
    surplus_reserve_minor,
)
from app.brain.signals import SignalKind
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.models import Item, Listing, Signal, UsageDaily

log = structlog.get_logger("app.brain.publish")

DEFAULT_AUCTION_SECONDS = 30


@dataclass(frozen=True, slots=True)
class Published:
    signal_id: uuid.UUID
    listing_id: uuid.UUID | None
    kind: str
    sku: str
    qty: Decimal
    reserve_minor: int | None
    skipped_reason: str | None = None

    @property
    def listed(self) -> bool:
        return self.listing_id is not None


async def publish_signals(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    restaurant_id: uuid.UUID | None = None,
    currency: str = "INR",
    closes_in_seconds: int = DEFAULT_AUCTION_SECONDS,
    prices: ReferencePrices | None = None,
    now: datetime | None = None,
) -> list[Published]:
    """Turn every unconsumed signal into an open auction.

    A signal is consumed exactly once — `consumed_at` is set whether or not a
    listing resulted, so an unpriceable item does not get retried on every
    tick forever.
    """
    now = now or datetime.now(UTC)
    prices = prices or default_reference_prices()

    stmt = select(Signal).where(Signal.consumed_at.is_(None))
    if restaurant_id is not None:
        stmt = stmt.where(Signal.restaurant_id == restaurant_id)
    signals = (await session.execute(stmt.order_by(Signal.created_at))).scalars().all()

    results: list[Published] = []
    for signal in signals:
        item = await session.get(Item, signal.item_id)
        if item is None:
            signal.consumed_at = now
            results.append(
                Published(
                    signal.id, None, signal.kind, "?", signal.qty, None, "no such item"
                )
            )
            continue

        if signal.kind == SignalKind.SURPLUS:
            kind = ListingKind.SURPLUS
            # A lot bigger than one kitchen can eat before it spoils draws ZERO
            # bids — every agent correctly refuses it. Split it so several can
            # each take a share. See app/brain/parcels.py.
            typical = await _typical_daily_usage(
                session, item_sku=item.sku, exclude_restaurant=signal.restaurant_id
            )
            plan = plan_parcels(
                signal.qty,
                typical_daily_usage=typical,
                days_of_life=signal.days_of_life,
            )
            if plan.split:
                results.extend(
                    await _publish_parcels(
                        session,
                        redis,
                        signal=signal,
                        item=item,
                        plan=plan,
                        currency=currency,
                        closes_in_seconds=closes_in_seconds,
                        prices=prices,
                        now=now,
                    )
                )
                signal.consumed_at = now
                await session.flush()
                continue
            reserve = surplus_reserve_minor(
                item.sku, signal.qty, signal.days_of_life, prices=prices
            )
        else:
            kind = ListingKind.SHORTAGE
            # For a SHORTAGE this reserve is the buyer's walk-away price, and
            # therefore the mandate cap. It is never published on the bus.
            reserve = shortage_walkaway_minor(item.sku, signal.qty, prices=prices)

        if reserve is None:
            # No reference price. Better to list nothing than to invent a
            # number and let agents bid against a fiction.
            signal.consumed_at = now
            log.warning(
                "publish.no_reference_price", sku=item.sku, signal_id=str(signal.id)
            )
            results.append(
                Published(
                    signal.id,
                    None,
                    signal.kind,
                    item.sku,
                    signal.qty,
                    None,
                    "no reference price",
                )
            )
            continue

        listing = await exchange_service.create_listing(
            session,
            redis,
            restaurant_id=signal.restaurant_id,
            kind=kind,
            item_id=item.id,
            qty=signal.qty,
            unit=item.unit,
            reserve_minor=reserve,
            currency=currency,
            closes_in_seconds=closes_in_seconds,
            now=now,
        )
        signal.consumed_at = now
        await session.flush()

        log.info(
            "publish.listed",
            signal_id=str(signal.id),
            listing_id=str(listing.id),
            kind=signal.kind,
            sku=item.sku,
            qty=str(signal.qty),
            reserve_minor=reserve,
        )
        results.append(
            Published(signal.id, listing.id, signal.kind, item.sku, signal.qty, reserve)
        )

    if results:
        log.info(
            "publish.round_complete",
            signals=len(results),
            listed=sum(1 for r in results if r.listed),
        )
    return results


async def open_listings_for(
    session: AsyncSession, restaurant_id: uuid.UUID
) -> list[Listing]:
    return list(
        (
            await session.execute(
                select(Listing).where(
                    Listing.restaurant_id == restaurant_id, Listing.status == "open"
                )
            )
        )
        .scalars()
        .all()
    )


async def _typical_daily_usage(
    session: AsyncSession, *, item_sku: str, exclude_restaurant: uuid.UUID
) -> Decimal:
    """Median daily usage of this item across the OTHER kitchens.

    A market view, not the seller's own — the seller is by definition the one
    who over-ordered, so their usage is the worst possible guide to what a
    buyer can absorb. Falls back to the seller's own rate when the market has
    no history yet.
    """
    rows = (
        await session.execute(
            select(UsageDaily.restaurant_id, func.avg(UsageDaily.qty_used))
            .join(Item, Item.id == UsageDaily.item_id)
            .where(Item.sku == item_sku, UsageDaily.restaurant_id != exclude_restaurant)
            .group_by(UsageDaily.restaurant_id)
        )
    ).all()
    rates = sorted(Decimal(str(r[1])) for r in rows if r[1] is not None)
    if not rates:
        own = (
            await session.execute(
                select(func.avg(UsageDaily.qty_used))
                .join(Item, Item.id == UsageDaily.item_id)
                .where(
                    Item.sku == item_sku,
                    UsageDaily.restaurant_id == exclude_restaurant,
                )
            )
        ).scalar_one_or_none()
        return Decimal(str(own)) if own else Decimal(0)
    return rates[len(rates) // 2]


async def _publish_parcels(
    session: AsyncSession,
    redis: aioredis.Redis,
    *,
    signal: Signal,
    item: Item,
    plan: ParcelPlan,
    currency: str,
    closes_in_seconds: int,
    prices: ReferencePrices,
    now: datetime,
) -> list[Published]:
    """One listing per parcel, all sharing a `parcel_group_id`.

    The reserve is computed PER PARCEL from its own quantity, so the price per
    kg is identical across parcels — buyers are choosing a size, not a deal.
    """
    group_id = uuid.uuid4()
    out: list[Published] = []

    # Parcels close in SEQUENCE, not all at the same instant.
    #
    # Opening them simultaneously blocks the market: four kitchens bid on
    # parcel 1, all four then count that live bid as stock they are committed
    # to, and every one of them refuses parcel 2 — even though three are about
    # to lose. Staggering lets the losers free up and bid on the next parcel,
    # which is how a real seller would run it anyway.
    stagger = max(5, closes_in_seconds // 2)
    out: list[Published] = []

    for index, qty in enumerate(plan.quantities, start=1):
        reserve = surplus_reserve_minor(
            item.sku, qty, signal.days_of_life, prices=prices
        )
        if reserve is None:
            out.append(
                Published(
                    signal.id,
                    None,
                    signal.kind,
                    item.sku,
                    qty,
                    None,
                    "no reference price",
                )
            )
            continue

        listing = await exchange_service.create_listing(
            session,
            redis,
            restaurant_id=signal.restaurant_id,
            kind=ListingKind.SURPLUS,
            item_id=item.id,
            qty=qty,
            unit=item.unit,
            reserve_minor=reserve,
            currency=currency,
            closes_in_seconds=closes_in_seconds + stagger * (index - 1),
            now=now,
        )
        listing.parcel_group_id = group_id
        listing.parcel_index = index
        listing.parcel_count = len(plan.quantities)
        await session.flush()

        out.append(
            Published(signal.id, listing.id, signal.kind, item.sku, qty, reserve)
        )

    log.info(
        "publish.split_into_parcels",
        signal_id=str(signal.id),
        sku=item.sku,
        total=str(plan.total),
        parcels=len(plan.quantities),
        buyer_capacity=str(plan.buyer_capacity),
        reason=plan.reason,
    )
    return out
