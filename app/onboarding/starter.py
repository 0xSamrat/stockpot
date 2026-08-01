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
