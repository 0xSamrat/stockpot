"""Onboarding step 2 — "here is what your kitchen throws away".

The first number a new kitchen ever sees, and the only reason anyone gets past
the landing page. It is computed from THEIR OWN sales, which is what makes it
land — not a demo, not an industry average, their paneer.

⚠️ IT IS AN ESTIMATE AND IT MUST SAY SO.

Square supplies SALES. Nothing anywhere measures spoilage — not Square, not us.
So waste is inferred: usage over a window, times an assumed spoilage rate for
perishable items. `docs/plans/onboarding.md` A1 argues the working should be
shown and the rate made adjustable, and that is what `assumptions` is for.

The same discipline as `GET /data-sources`: never present a derived number as
a measured one. A judge who asks "how do you know they wasted 47kg?" must get
a real answer, and "we assumed 12%" is a real answer. "It came from Square" is
not, and would be false.

WHY THE RATE VARIES BY SHELF LIFE. A flat percentage would claim basmati rice
spoils as fast as paneer. Rice keeps for a year; fresh paneer is gone in five
days. Waste concentrates almost entirely in short-life items, so the rate is
banded by `shelf_life_days` and long-life staples are treated as near-zero.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.pricing import default_reference_prices
from app.models import Item, UsageDaily

log = structlog.get_logger("app.brain.waste")

DEFAULT_WINDOW_DAYS = 90

# Assumed share of an ingredient that is bought and never served, banded by how
# fast it dies. Deliberately conservative — a number that flatters the pitch is
# worse than useless, because the first owner who checks it stops believing
# everything else on the screen.
#
# ⚠️ THESE ARE ASSUMPTIONS, NOT MEASUREMENTS. They are exposed in the response
# so an owner can replace them with a figure they actually know.
SPOILAGE_BY_SHELF_LIFE: tuple[tuple[int, str], ...] = (
    (3, "0.15"),  # paneer, spinach, fresh chicken — dies in days
    (7, "0.10"),  # cream, tomato, yogurt
    (30, "0.05"),  # butter, onion, potato, garlic
    (10_000, "0.01"),  # rice, dal, flour — a rounding error
)

DEFAULT_RATE = Decimal("0.10")


def spoilage_rate_for(shelf_life_days: int | None) -> Decimal:
    """The assumed rate for one item. Unknown shelf life gets the middle band
    rather than the worst one — guessing high inflates the headline."""
    if shelf_life_days is None:
        return DEFAULT_RATE
    for limit, rate in SPOILAGE_BY_SHELF_LIFE:
        if shelf_life_days <= limit:
            return Decimal(rate)
    return DEFAULT_RATE


@dataclass(frozen=True, slots=True)
class ItemWaste:
    sku: str
    name: str
    unit: str
    used_qty: Decimal
    wasted_qty: Decimal
    wasted_minor: int
    spoilage_rate: Decimal
    shelf_life_days: int | None
    priced: bool  # False -> counted in qty but NOT in money


@dataclass(frozen=True, slots=True)
class WasteEstimate:
    """What a kitchen threw away, and how we think we know."""

    restaurant_id: uuid.UUID
    window_days: int
    days_with_data: int
    currency: str
    total_wasted_minor: int
    items: list[ItemWaste] = field(default_factory=list)

    @property
    def is_estimate(self) -> bool:
        """Always true. Kept as a property so no caller can forget to say it."""
        return True

    @property
    def worst(self) -> ItemWaste | None:
        """The single line worth putting on screen."""
        return max(self.items, key=lambda i: i.wasted_minor, default=None)


def _round(qty: Decimal) -> Decimal:
    return qty.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


async def estimate_waste(
    session: AsyncSession,
    *,
    restaurant_id: uuid.UUID,
    window_days: int = DEFAULT_WINDOW_DAYS,
    today: date | None = None,
    rate_override: Decimal | None = None,
    currency: str = "INR",
) -> WasteEstimate:
    """Estimate what was bought and never served, over a window.

    `rate_override` replaces every band with one figure — for the owner who
    says "our spoilage is 6%, not your guess". That is the whole point of
    showing the assumption.

    Items with no reference price still contribute QUANTITY but contribute
    ZERO money, and are flagged `priced=False`. Inventing a price to make the
    headline bigger is exactly the kind of thing that unravels in questioning.
    """
    today = today or date.today()
    since = today - timedelta(days=window_days)

    rows = (
        await session.execute(
            select(
                UsageDaily.item_id,
                UsageDaily.qty_used,
                UsageDaily.day,
            ).where(
                UsageDaily.restaurant_id == restaurant_id,
                UsageDaily.day >= since,
                UsageDaily.day <= today,
            )
        )
    ).all()

    if not rows:
        log.info("waste.no_usage", restaurant_id=str(restaurant_id))
        return WasteEstimate(
            restaurant_id=restaurant_id,
            window_days=window_days,
            days_with_data=0,
            currency=currency,
            total_wasted_minor=0,
        )

    used: dict[uuid.UUID, Decimal] = {}
    days: set[date] = set()
    for item_id, qty, day in rows:
        used[item_id] = used.get(item_id, Decimal(0)) + qty
        days.add(day)

    items = {
        i.id: i
        for i in (
            await session.execute(
                select(Item).where(Item.restaurant_id == restaurant_id)
            )
        )
        .scalars()
        .all()
    }
    # ⚠️ FROM THE SEED FILE, NOT THE `reference_prices` TABLE.
    #
    # The table exists but is never populated — `app/brain/pricing.py` reads
    # `seeds/reference-prices.json` directly and is the single price authority
    # in this app. Querying the table instead produced a perfectly formed
    # ₹0.00 headline: every quantity right, every price missing.
    #
    # One source of truth for a price, and this is it.
    prices = default_reference_prices()

    lines: list[ItemWaste] = []
    total = 0
    for item_id, used_qty in used.items():
        item = items.get(item_id)
        if item is None:
            continue
        rate = (
            rate_override
            if rate_override is not None
            else (spoilage_rate_for(item.shelf_life_days))
        )
        wasted = _round(used_qty * rate)

        price_minor = prices.get(item.sku)
        priced = price_minor is not None
        minor = int(wasted * price_minor) if price_minor else 0
        total += minor

        lines.append(
            ItemWaste(
                sku=item.sku,
                name=item.name,
                unit=item.unit,
                used_qty=_round(used_qty),
                wasted_qty=wasted,
                wasted_minor=minor,
                spoilage_rate=rate,
                shelf_life_days=item.shelf_life_days,
                priced=priced,
            )
        )

    lines.sort(key=lambda i: i.wasted_minor, reverse=True)
    estimate = WasteEstimate(
        restaurant_id=restaurant_id,
        window_days=window_days,
        days_with_data=len(days),
        currency=currency,
        total_wasted_minor=total,
        items=lines,
    )
    log.info(
        "waste.estimated",
        restaurant_id=str(restaurant_id),
        window_days=window_days,
        days_with_data=len(days),
        total_wasted_minor=total,
        items=len(lines),
        # Say it in the log too. This number is an inference, everywhere.
        basis="estimate",
    )
    return estimate
