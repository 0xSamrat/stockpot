"""Give a brand new kitchen something to work with.

⚠️ WHY THIS IS NOT `app/seed.py`. That module starts with `wipe(session)` — it
clears every restaurant, order and listing in the database. It builds the
whole demo world and can never be pointed at a single kitchen. Running it for
a signup would delete the demo mid-show.

So this does the same shape of work for ONE kitchen and touches nothing else.

The reason it exists at all: a kitchen with no sales history has no usage, so
its waste number is blank, its agent has nothing to reason about, and the
signup path dead-ends on an empty screen. That is the opposite of the point.

Everything written here is LABELLED `"source": "generated"` in the order's raw
payload, exactly as the seed does, so `GET /data-sources` keeps counting real
Square sales separately from made-up ones. Nothing here is ever presented as
real trading.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain import store as brain_store
from app.brain.recipes import default_recipe_book
from app.clients.inventory import Order, OrderLine
from app.models import Item, StockSnapshot

log = structlog.get_logger("app.onboarding.starter")

D = Decimal

# Shorter than the seed's 90. Enough for a believable daily-usage figure and a
# waste number, without writing three months of rows while somebody waits on a
# signup form.
HISTORY_DAYS = 45

# The same seven the demo kitchens stock, so a new kitchen can actually trade
# with them — a market where nobody holds the same ingredients is not a market.
STOCKED = ("paneer", "butter", "tomato", "onion", "cream", "garlic", "chicken")

DISHES_PER_DAY = 28


async def give_starter_history(
    session: AsyncSession,
    restaurant_id,
    *,
    today: date | None = None,
) -> dict:
    """Items, ~45 days of orders, usage, and stock on the shelf.

    Idempotent by inspection: if the kitchen already has items, it does
    nothing and says so. Someone clicking twice must not double their history.
    """
    today = today or datetime.now(UTC).date()
    book = default_recipe_book()

    already = (
        (
            await session.execute(
                select(Item).where(Item.restaurant_id == restaurant_id).limit(1)
            )
        )
        .scalars()
        .first()
    )
    if already is not None:
        return {"created": False, "reason": "this kitchen already has stock"}

    for sku in STOCKED:
        session.add(
            Item(
                restaurant_id=restaurant_id,
                sku=sku,
                name=sku.replace("_", " ").title(),
                unit=book.units[sku],
                shelf_life_days=book.shelf_life_days[sku],
                # Lead time must be SHORTER than shelf life or the item is
                # permanently "short" — you could never hold enough to cover
                # the reorder wait without it spoiling. Same reasoning, and
                # the same arithmetic, as app/seed.py.
                reorder_lead_time_days=max(
                    1, min(3, (book.shelf_life_days[sku] or 4) - 1)
                ),
            )
        )
    await session.flush()

    orders = []
    for n in range(1, HISTORY_DAYS + 1):
        day = today - timedelta(days=n)
        volume = DISHES_PER_DAY + (12 if day.weekday() >= 5 else 0)
        orders.append(
            Order(
                provider_order_id=f"{restaurant_id}-starter-{n}",
                occurred_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
                lines=[
                    OrderLine(dish_sku="PANEER_BUTTER_MASALA", qty=D(volume)),
                    OrderLine(dish_sku="BUTTER_CHICKEN", qty=D(volume) / D(2)),
                ],
                # LABELLED, so /data-sources never counts this as real.
                raw={
                    "source": "generated",
                    "generator": "app.onboarding.starter",
                    "reason": "starter history for a new signup, not real sales",
                },
            )
        )
    await brain_store.store_orders(session, restaurant_id, orders)
    await brain_store.rebuild_usage(
        session,
        restaurant_id,
        book=book,
        since=datetime.combine(
            today - timedelta(days=HISTORY_DAYS + 1),
            datetime.min.time(),
            tzinfo=UTC,
        ),
    )

    # Stock sized against the usage we just computed, so the numbers on screen
    # agree with each other.
    rates = await brain_store.usage_rates(session, restaurant_id, today=today)
    items = (
        (await session.execute(select(Item).where(Item.restaurant_id == restaurant_id)))
        .scalars()
        .all()
    )
    for item in items:
        usage = rates.get(item.id, D("1"))
        shelf = D(item.shelf_life_days or 6)
        days = min(D("4"), max(D("1"), shelf - D("1")))
        qty = (usage * days).quantize(D("0.001"))
        if qty <= 0:
            continue
        session.add(
            StockSnapshot(
                restaurant_id=restaurant_id,
                item_id=item.id,
                qty=qty,
                expires_on=today + timedelta(days=int(shelf)),
                taken_at=datetime.now(UTC),
                # ⚠️ NOBODY LOOKED AT A SHELF FOR THIS. Marked so onboarding
                # does not tick "count what is on your shelf" on the owner's
                # behalf — which it did, and which then skipped that screen.
                source="generated",
            )
        )
    await session.flush()

    log.info(
        "starter.history_created",
        restaurant_id=str(restaurant_id),
        items=len(STOCKED),
        days=HISTORY_DAYS,
    )
    return {
        "created": True,
        "items": len(STOCKED),
        "days_of_history": HISTORY_DAYS,
    }


async def suggest_counts(
    session: AsyncSession,
    restaurant_id,
    *,
    today: date | None = None,
) -> list[dict]:
    """Plausible quantities for a fridge nobody has walked into yet.

    ⚠️ THIS WRITES NOTHING. It hands numbers back for a person to look at and
    accept. Saving them here would tick "count what is on your shelf" on the
    owner's behalf, which is precisely the bug `StockSnapshot.source` exists to
    record — and it would put stock the agent trusts behind a button nobody
    read.

    ⚠️ THE NUMBERS COME FROM THAT KITCHEN'S OWN SALES, not a fixed table. A
    kitchen selling 40 curries a day gets a bigger fridge than one selling
    four, so a Square account with real orders behind it produces quantities
    that match what it actually sells.

    ⚠️ DAYS OF COVER ARE DELIBERATELY UNEVEN. Give every ingredient the same
    three days and every kitchen looks identical, no signal ever fires, and
    the market is silent — the exact failure `qty_for` in
    `scripts/square-ring-up-sales.py` was written to avoid. Some items land
    with more cover than shelf life (a SURPLUS: it will spoil before it is
    used) and some with less than the reorder wait (a SHORTAGE). That is what
    makes a market on the first run.

    Deterministic in (restaurant, sku), never random, so the same kitchen gets
    the same suggestion after a restart.
    """
    today = today or datetime.now(UTC).date()
    rates = await brain_store.usage_rates(session, restaurant_id, today=today)
    items = (
        (
            await session.execute(
                select(Item)
                .where(Item.restaurant_id == restaurant_id)
                .order_by(Item.name)
            )
        )
        .scalars()
        .all()
    )

    out: list[dict] = []
    for item in items:
        usage = rates.get(item.id, D("0"))
        shelf = int(item.shelf_life_days or 6)
        lead = int(item.reorder_lead_time_days or 3)

        # 0, 1 or 2 — a third of the shelf short, a third comfortable, a third
        # holding more than it can get through.
        bucket = (
            int.from_bytes(
                hashlib.sha256(f"{restaurant_id}|{item.sku}".encode()).digest()[:2],
                "big",
            )
            % 3
        )
        if bucket == 0:
            days = max(D("0.5"), D(lead) - D("1.5"))  # short: will need buying
        elif bucket == 1:
            days = D(max(1, min(shelf - 1, lead + 1)))  # comfortable
        else:
            days = D(shelf + 2)  # more than it can use: will spoil

        # No sales for this ingredient yet, so there is no usage to scale from.
        # A day's worth of nothing is nothing; suggest a token amount instead
        # of a zero that reads as "we checked and it is empty".
        qty = (usage * days) if usage > 0 else D("2")
        out.append(
            {
                "sku": item.sku,
                "name": item.name,
                "unit": item.unit,
                "qty": str(qty.quantize(D("0.001"))),
                "days_of_cover": str(days.quantize(D("0.1"))),
                "from_your_sales": usage > 0,
            }
        )
    return out
