"""Database reads and writes for the resource brain.

The arithmetic lives in `signals.py` and `recipes.py` and is pure. This module
only fetches what that arithmetic needs and stores what it decided.

Two idempotency guarantees, both enforced by the database rather than by
careful code:

  - `orders_raw` is unique on (restaurant_id, provider_order_id), so replaying
    a webhook cannot create a second row (P2-03).
  - `usage_daily` is keyed on (restaurant_id, item_id, day) and the upsert
    SETS the value rather than adding to it, so re-running the rollup over the
    same orders produces the same totals (P3-02).

The second one is the subtle one. An incrementing upsert would look correct in
a single run and silently double every figure on a retry.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

import structlog
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.recipes import RecipeBook, expand_orders
from app.clients.inventory import Order, OrderLine
from app.models import Item, OrderRaw, Signal, UsageDaily

log = structlog.get_logger("app.brain.store")

# How far back to average when computing days_of_cover.
DEFAULT_USAGE_WINDOW_DAYS = 14


@dataclass(frozen=True, slots=True)
class StockPosition:
    """Current stock for one item, resolved across lots."""

    item_id: uuid.UUID
    sku: str
    unit: str
    qty: Decimal
    earliest_expiry: date | None
    reorder_lead_time_days: int


# --------------------------------------------------------------------------
# Orders
# --------------------------------------------------------------------------


def _order_payload(order: Order) -> dict:
    """Canonical shape stored in `orders_raw.payload_jsonb`.

    The provider's own body is kept under `raw`, but the lines are normalised
    so the rollup does not need a parser per POS. Square, MarketMan and the
    fake all land in the same shape.
    """
    return {
        "lines": [{"dish_sku": ln.dish_sku, "qty": str(ln.qty)} for ln in order.lines],
        "raw": order.raw,
    }


async def store_orders(
    session: AsyncSession,
    restaurant_id: uuid.UUID,
    orders: list[Order],
) -> int:
    """Insert orders, skipping ones already seen. Returns the number added.

    P2-03: replaying the same webhook twice creates one row, because the
    conflict is resolved by the database, not by a read-then-write race.
    """
    if not orders:
        return 0

    stmt = (
        pg_insert(OrderRaw)
        .values(
            [
                {
                    "restaurant_id": restaurant_id,
                    "provider_order_id": o.provider_order_id,
                    "payload_jsonb": _order_payload(o),
                    "occurred_at": o.occurred_at,
                }
                for o in orders
            ]
        )
        .on_conflict_do_nothing(
            index_elements=[OrderRaw.restaurant_id, OrderRaw.provider_order_id]
        )
        .returning(OrderRaw.id)
    )
    inserted = len((await session.execute(stmt)).scalars().all())
    log.info(
        "orders.stored",
        restaurant_id=str(restaurant_id),
        offered=len(orders),
        inserted=inserted,
    )
    return inserted


async def load_orders(
    session: AsyncSession,
    restaurant_id: uuid.UUID,
    *,
    since: datetime,
) -> list[Order]:
    rows = (
        (
            await session.execute(
                select(OrderRaw).where(
                    OrderRaw.restaurant_id == restaurant_id,
                    OrderRaw.occurred_at >= since,
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        Order(
            provider_order_id=r.provider_order_id,
            occurred_at=r.occurred_at,
            lines=[
                OrderLine(dish_sku=ln["dish_sku"], qty=Decimal(ln["qty"]))
                for ln in (r.payload_jsonb or {}).get("lines", [])
            ],
            raw=(r.payload_jsonb or {}).get("raw", {}),
        )
        for r in rows
    ]


# --------------------------------------------------------------------------
# P3-02 — the usage rollup
# --------------------------------------------------------------------------


async def _sku_to_item_id(
    session: AsyncSession, restaurant_id: uuid.UUID
) -> dict[str, uuid.UUID]:
    rows = (
        (await session.execute(select(Item).where(Item.restaurant_id == restaurant_id)))
        .scalars()
        .all()
    )
    return {r.sku: r.id for r in rows}


async def rebuild_usage(
    session: AsyncSession,
    restaurant_id: uuid.UUID,
    *,
    book: RecipeBook,
    since: datetime,
) -> int:
    """Recompute `usage_daily` from `orders_raw`. Idempotent.

    Recomputes rather than increments, and the upsert SETS `qty_used`. Running
    this twice over the same orders leaves the same numbers — which is the
    whole of P3-02's acceptance test.

    Ingredients with no matching `items` row are skipped: a recipe can name
    something this particular kitchen does not stock.
    """
    orders = await load_orders(session, restaurant_id, since=since)
    usage = expand_orders(orders, book)
    if not usage:
        return 0

    sku_to_id = await _sku_to_item_id(session, restaurant_id)
    rows = [
        {
            "restaurant_id": restaurant_id,
            "item_id": sku_to_id[sku],
            "day": day,
            "qty_used": qty,
        }
        for (sku, day), qty in usage.items()
        if sku in sku_to_id
    ]
    if not rows:
        return 0

    stmt = pg_insert(UsageDaily).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[
            UsageDaily.restaurant_id,
            UsageDaily.item_id,
            UsageDaily.day,
        ],
        # SET, not add. An incrementing upsert looks right on the first run and
        # silently doubles everything on a retry.
        set_={"qty_used": stmt.excluded.qty_used},
    )
    await session.execute(stmt)
    log.info("usage.rebuilt", restaurant_id=str(restaurant_id), rows=len(rows))
    return len(rows)


# --------------------------------------------------------------------------
# Current stock
# --------------------------------------------------------------------------

_CURRENT_STOCK_SQL = text(
    """
    WITH latest AS (
        SELECT item_id, MAX(taken_at) AS taken_at
        FROM stock_snapshots
        WHERE restaurant_id = :restaurant_id
        GROUP BY item_id
    )
    SELECT s.item_id,
           SUM(s.qty)          AS qty,
           MIN(s.expires_on)   AS earliest_expiry
    FROM stock_snapshots s
    JOIN latest l ON l.item_id = s.item_id AND l.taken_at = s.taken_at
    WHERE s.restaurant_id = :restaurant_id
    GROUP BY s.item_id
    """
)


async def current_stock(
    session: AsyncSession, restaurant_id: uuid.UUID
) -> list[StockPosition]:
    """Stock as of the most recent sync, one row per item.

    An item can hold several lots with different expiry dates. Quantities are
    summed; the expiry taken is the EARLIEST, because that is the lot that
    spoils first and therefore the one that drives `days_of_life`. Lots with no
    expiry date are ignored by MIN, so a mix of dated and undated lots is
    judged on the dated ones.
    """
    rows = (
        await session.execute(_CURRENT_STOCK_SQL, {"restaurant_id": restaurant_id})
    ).all()
    if not rows:
        return []

    items = {
        r.id: r
        for r in (
            await session.execute(
                select(Item).where(Item.restaurant_id == restaurant_id)
            )
        )
        .scalars()
        .all()
    }
    positions = []
    for item_id, qty, earliest in rows:
        item = items.get(item_id)
        if item is None:
            continue
        positions.append(
            StockPosition(
                item_id=item_id,
                sku=item.sku,
                unit=item.unit,
                qty=qty,
                earliest_expiry=earliest,
                reorder_lead_time_days=item.reorder_lead_time_days,
            )
        )
    return sorted(positions, key=lambda p: p.sku)


async def usage_rates(
    session: AsyncSession,
    restaurant_id: uuid.UUID,
    *,
    today: date,
    window_days: int = DEFAULT_USAGE_WINDOW_DAYS,
) -> dict[uuid.UUID, Decimal]:
    """Mean daily usage per item, over the days we have actually been watching.

    Days with no sales count as zero — they are real days on which nothing was
    used, and dropping them would overstate demand and make everything look
    short. Mirrors `recipes.average_daily_usage`, but in SQL over stored rows.

    ⚠️ DIVIDED BY THE SPAN WE HAVE, NOT A FLAT `window_days`.

    It used to always divide by 14. A kitchen that connected a real till
    yesterday has ONE day of sales, and reporting a fourteenth of it inverted
    the entire brain: days of cover read 14x too long, so nothing was ever
    short, everything looked like more than they could use, and the agent
    tried to sell the whole fridge. Measured before the fix — 0.300 where the
    truth was 4.200.

    The distinction that makes this correct: a quiet day INSIDE the span is a
    real zero and still counts. A day BEFORE we ever saw this kitchen is not —
    we were not watching, and nothing was sold to us.

    ⚠️ ESTABLISHED KITCHENS ARE UNAFFECTED. With 90 days of history the span
    is still the full window, so every seeded kitchen produces byte-identical
    numbers. Pinned by test_a_long_history_is_averaged_over_the_full_window,
    because six other places read this figure.
    """
    start = today - timedelta(days=window_days)
    end = today - timedelta(days=1)

    # Today is fetched too, but only USED when it is all there is — see below.
    rows = (
        await session.execute(
            select(UsageDaily.item_id, UsageDaily.qty_used, UsageDaily.day).where(
                UsageDaily.restaurant_id == restaurant_id,
                UsageDaily.day >= start,
                UsageDaily.day <= today,
            )
        )
    ).all()

    settled = [(i, q, d) for i, q, d in rows if d <= end]

    if settled:
        # The window ends yesterday on purpose: today is a half-finished day
        # and counting it drags every average down.
        usable = settled
        first_seen = min(d for _, _, d in settled)
        span = min(window_days, (end - first_seen).days + 1)
    else:
        # Nothing before today. Someone has just pasted a real POS key and
        # rung up sales; reporting zero would tell them their sales never
        # arrived. One day of data, treated as one day.
        usable = [(i, q, d) for i, q, d in rows if d == today]
        span = 1

    if not usable:
        return {}

    totals: dict[uuid.UUID, Decimal] = {}
    for item_id, qty, _day in usable:
        totals[item_id] = totals.get(item_id, Decimal(0)) + qty
    return {
        item_id: (total / Decimal(max(span, 1))).quantize(Decimal("0.001"))
        for item_id, total in totals.items()
    }


# --------------------------------------------------------------------------
# P3-04 — signal persistence, deduped
# --------------------------------------------------------------------------


async def record_signal(
    session: AsyncSession,
    *,
    restaurant_id: uuid.UUID,
    item_id: uuid.UUID,
    kind: str,
    day: date,
    qty: Decimal,
    days_of_cover: Decimal | None,
    days_of_life: Decimal | None,
) -> bool:
    """Insert one signal. Returns True if it was new.

    Deduped by the database on (restaurant_id, item_id, kind, day) — DELTA 3.
    The brain ticks every few seconds; without this, one spoiling batch of
    paneer would fire a signal on every tick and flood the market.
    """
    stmt = (
        pg_insert(Signal)
        .values(
            restaurant_id=restaurant_id,
            item_id=item_id,
            kind=kind,
            day=day,
            qty=qty,
            days_of_cover=days_of_cover,
            days_of_life=days_of_life,
        )
        .on_conflict_do_nothing(
            index_elements=[
                Signal.restaurant_id,
                Signal.item_id,
                Signal.kind,
                Signal.day,
            ]
        )
        .returning(Signal.id)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None
