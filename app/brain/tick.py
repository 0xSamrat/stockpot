"""P3-04 — one pass of the resource brain.

For every restaurant, for every item it stocks:

    current stock + average daily usage + earliest expiry
        -> days_of_cover, days_of_life
        -> SHORTAGE / SURPLUS / nothing
        -> a `signals` row, deduped per (restaurant, item, kind, day)

Deliberately NOT in here: creating listings. A signal is an observation; an
agent decides whether to act on it. Keeping that seam means the brain stays
pure arithmetic and the LLM stays out of the exchange.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain import store
from app.brain.recipes import RecipeBook, default_recipe_book
from app.brain.signals import DEFAULT_MIN_QTY, SignalInput, evaluate
from app.models import Restaurant

log = structlog.get_logger("app.brain.tick")


@dataclass(frozen=True, slots=True)
class TickResult:
    restaurant_id: uuid.UUID
    evaluated: int
    emitted: int
    duplicates: int
    kinds: dict[str, int]


async def tick_restaurant(
    session: AsyncSession,
    restaurant_id: uuid.UUID,
    *,
    today: date | None = None,
    book: RecipeBook | None = None,
    window_days: int = store.DEFAULT_USAGE_WINDOW_DAYS,
    min_qty: Decimal = DEFAULT_MIN_QTY,
) -> TickResult:
    today = today or datetime.now(UTC).date()
    book = book or default_recipe_book()

    positions = await store.current_stock(session, restaurant_id)
    rates = await store.usage_rates(
        session, restaurant_id, today=today, window_days=window_days
    )

    emitted = duplicates = 0
    kinds: dict[str, int] = {}

    for pos in positions:
        result = evaluate(
            SignalInput(
                sku=pos.sku,
                unit=pos.unit,
                stock_qty=pos.qty,
                avg_daily_usage=rates.get(pos.item_id, Decimal(0)),
                reorder_lead_time_days=pos.reorder_lead_time_days,
                earliest_expiry=pos.earliest_expiry,
                today=today,
            ),
            min_qty=min_qty,
        )
        if result.kind is None:
            continue

        was_new = await store.record_signal(
            session,
            restaurant_id=restaurant_id,
            item_id=pos.item_id,
            kind=str(result.kind),
            day=today,
            qty=result.qty,
            days_of_cover=result.days_of_cover,
            days_of_life=result.days_of_life,
        )
        if was_new:
            emitted += 1
            kinds[str(result.kind)] = kinds.get(str(result.kind), 0) + 1
            log.info(
                "signal.emitted",
                restaurant_id=str(restaurant_id),
                sku=pos.sku,
                kind=str(result.kind),
                qty=str(result.qty),
                days_of_cover=str(result.days_of_cover),
                days_of_life=str(result.days_of_life),
                suppressed=str(result.suppressed) if result.suppressed else None,
                reason=result.reason,
            )
        else:
            duplicates += 1

    return TickResult(
        restaurant_id=restaurant_id,
        evaluated=len(positions),
        emitted=emitted,
        duplicates=duplicates,
        kinds=kinds,
    )


async def tick_all(
    session: AsyncSession,
    *,
    today: date | None = None,
    book: RecipeBook | None = None,
) -> list[TickResult]:
    """One brain pass across every restaurant.

    One restaurant blowing up must not stop the others: on a six-kitchen demo,
    five working markets beat none.
    """
    ids = (await session.execute(select(Restaurant.id))).scalars().all()
    results = []
    for rid in ids:
        try:
            results.append(await tick_restaurant(session, rid, today=today, book=book))
        except Exception:
            log.exception("brain.tick_failed", restaurant_id=str(rid))
    return results
