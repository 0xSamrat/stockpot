"""P3-02 (usage rollup, idempotent) and P3-04 (brain tick, deduped).

Against real Postgres. P3-04's acceptance: seeded data produces exactly the
expected SHORTAGE and SURPLUS set — not "some signals", the exact set.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.brain import store, tick
from app.brain.recipes import default_recipe_book
from app.clients.inventory import Order, OrderLine
from app.models import Item, Restaurant, Signal, StockSnapshot, UsageDaily

D = Decimal
TODAY = date(2026, 8, 1)


@pytest.fixture
def book():
    return default_recipe_book()


@pytest.fixture
async def kitchen(db_session, book):
    """One restaurant stocking every ingredient the recipe book uses."""
    r = Restaurant(name="Brain Test Kitchen")
    db_session.add(r)
    await db_session.flush()

    items = {}
    for sku in book.item_skus:
        item = Item(
            restaurant_id=r.id,
            sku=sku,
            name=sku.replace("_", " ").title(),
            unit=book.units[sku],
            shelf_life_days=book.shelf_life_days[sku],
            reorder_lead_time_days=3,
        )
        db_session.add(item)
        items[sku] = item
    await db_session.flush()
    return {"restaurant": r, "items": items}


def _order(oid: str, dish: str, qty: str, day: date) -> Order:
    return Order(
        provider_order_id=oid,
        occurred_at=datetime(day.year, day.month, day.day, 12, 0, tzinfo=UTC),
        lines=[OrderLine(dish_sku=dish, qty=D(qty))],
        raw={"source": "test"},
    )


async def _stock(db_session, kitchen, sku, qty, expires_on, taken_at=None):
    db_session.add(
        StockSnapshot(
            restaurant_id=kitchen["restaurant"].id,
            item_id=kitchen["items"][sku].id,
            qty=D(qty),
            expires_on=expires_on,
            taken_at=taken_at or datetime(2026, 8, 1, 6, 0, tzinfo=UTC),
        )
    )
    await db_session.flush()


# ==========================================================================
# Orders — P2-03's idempotency, which P3-02 depends on
# ==========================================================================


async def test_replaying_the_same_order_creates_one_row(db_session, kitchen):
    rid = kitchen["restaurant"].id
    orders = [_order("sq-1", "JEERA_RICE", "2", TODAY)]

    assert await store.store_orders(db_session, rid, orders) == 1
    assert await store.store_orders(db_session, rid, orders) == 0

    loaded = await store.load_orders(
        db_session, rid, since=datetime(2026, 7, 1, tzinfo=UTC)
    )
    assert len(loaded) == 1
    assert loaded[0].lines[0].dish_sku == "JEERA_RICE"
    assert loaded[0].lines[0].qty == D("2")


# ==========================================================================
# P3-02 — the rollup is idempotent
# ==========================================================================


async def test_rollup_writes_usage_daily(db_session, kitchen, book):
    rid = kitchen["restaurant"].id
    await store.store_orders(
        db_session, rid, [_order("sq-1", "PANEER_BUTTER_MASALA", "3", TODAY)]
    )
    await store.rebuild_usage(
        db_session, rid, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
    )

    row = (
        await db_session.execute(
            select(UsageDaily).where(
                UsageDaily.restaurant_id == rid,
                UsageDaily.item_id == kitchen["items"]["paneer"].id,
                UsageDaily.day == TODAY,
            )
        )
    ).scalar_one()
    assert row.qty_used == D("0.450")  # 150g x 3


async def test_rollup_run_twice_does_not_double_count(db_session, kitchen, book):
    """The P3-02 acceptance test. The upsert SETS qty_used rather than adding
    to it — an incrementing upsert looks right once and doubles on retry."""
    rid = kitchen["restaurant"].id
    since = datetime(2026, 7, 1, tzinfo=UTC)
    await store.store_orders(
        db_session, rid, [_order("sq-1", "PANEER_BUTTER_MASALA", "3", TODAY)]
    )

    await store.rebuild_usage(db_session, rid, book=book, since=since)
    await store.rebuild_usage(db_session, rid, book=book, since=since)
    await store.rebuild_usage(db_session, rid, book=book, since=since)

    row = (
        await db_session.execute(
            select(UsageDaily).where(
                UsageDaily.item_id == kitchen["items"]["paneer"].id,
                UsageDaily.day == TODAY,
            )
        )
    ).scalar_one()
    assert row.qty_used == D("0.450")


async def test_rollup_reflects_new_orders_on_a_rerun(db_session, kitchen, book):
    """Recomputing must pick up orders that arrived since the last run."""
    rid = kitchen["restaurant"].id
    since = datetime(2026, 7, 1, tzinfo=UTC)

    await store.store_orders(
        db_session, rid, [_order("sq-1", "PANEER_BUTTER_MASALA", "3", TODAY)]
    )
    await store.rebuild_usage(db_session, rid, book=book, since=since)

    await store.store_orders(
        db_session, rid, [_order("sq-2", "PANEER_BUTTER_MASALA", "1", TODAY)]
    )
    await store.rebuild_usage(db_session, rid, book=book, since=since)

    row = (
        await db_session.execute(
            select(UsageDaily).where(
                UsageDaily.item_id == kitchen["items"]["paneer"].id,
                UsageDaily.day == TODAY,
            )
        )
    ).scalar_one()
    assert row.qty_used == D("0.600")  # 4 dishes now, not 3


# ==========================================================================
# Current stock — several lots, one item
# ==========================================================================


async def test_lots_are_summed_and_the_earliest_expiry_wins(db_session, kitchen):
    """One item can hold several lots. The earliest expiry is the one that
    drives days_of_life, because it spoils first."""
    await _stock(db_session, kitchen, "paneer", "5", date(2026, 8, 6))
    await _stock(db_session, kitchen, "paneer", "3", date(2026, 8, 2))

    positions = {
        p.sku: p
        for p in await store.current_stock(db_session, kitchen["restaurant"].id)
    }
    assert positions["paneer"].qty == D("8.000")
    assert positions["paneer"].earliest_expiry == date(2026, 8, 2)


async def test_only_the_most_recent_sync_counts(db_session, kitchen):
    """Snapshots accumulate over time. Yesterday's stock level is history, not
    stock — using it would double-count every sync."""
    await _stock(
        db_session,
        kitchen,
        "paneer",
        "99",
        date(2026, 8, 9),
        taken_at=datetime(2026, 7, 30, 6, 0, tzinfo=UTC),
    )
    await _stock(
        db_session,
        kitchen,
        "paneer",
        "4",
        date(2026, 8, 5),
        taken_at=datetime(2026, 8, 1, 6, 0, tzinfo=UTC),
    )

    positions = {
        p.sku: p
        for p in await store.current_stock(db_session, kitchen["restaurant"].id)
    }
    assert positions["paneer"].qty == D("4.000")


# ==========================================================================
# P3-04 — the tick emits exactly the expected signal set
# ==========================================================================


async def test_seeded_data_produces_exactly_the_expected_signal_set(
    db_session, kitchen, book
):
    """The P3-04 acceptance test.

    Three items, three different outcomes:
      paneer   plenty of stock, dies in 1 day     -> SURPLUS
      chicken  almost none, 3-day lead time       -> SHORTAGE
      onion    comfortable, long-dated            -> nothing
    """
    rid = kitchen["restaurant"].id
    since = datetime(2026, 7, 1, tzinfo=UTC)

    # 14 days of steady trade so the usage window has something in it.
    orders = []
    for n in range(1, 15):
        day = TODAY - timedelta(days=n)
        orders.append(_order(f"pbm-{n}", "PANEER_BUTTER_MASALA", "14", day))
        orders.append(_order(f"bc-{n}", "BUTTER_CHICKEN", "14", day))
    await store.store_orders(db_session, rid, orders)
    await store.rebuild_usage(db_session, rid, book=book, since=since)

    # paneer: 0.150 * 14 = 2.1/day. 30kg on hand -> cover ~14 days, dies in 1.
    await _stock(db_session, kitchen, "paneer", "30", TODAY + timedelta(days=1))
    # chicken: 0.220 * 14 = 3.08/day. 1kg on hand -> cover ~0.3 days, lead 3.
    await _stock(db_session, kitchen, "chicken", "1", TODAY + timedelta(days=30))
    # onion: used by both dishes, long-dated, plenty in stock.
    await _stock(db_session, kitchen, "onion", "40", TODAY + timedelta(days=25))

    result = await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)

    rows = (
        (await db_session.execute(select(Signal).where(Signal.restaurant_id == rid)))
        .scalars()
        .all()
    )
    by_sku = {
        next(s for s, i in kitchen["items"].items() if i.id == r.item_id): r.kind
        for r in rows
    }

    assert by_sku == {"paneer": "SURPLUS", "chicken": "SHORTAGE"}
    assert result.emitted == 2
    assert result.kinds == {"SURPLUS": 1, "SHORTAGE": 1}


async def test_the_same_signal_does_not_fire_on_every_tick(db_session, kitchen, book):
    """P3-04's dedup. The brain ticks every 10 seconds; without the unique key
    on (restaurant, item, kind, day) one spoiling batch of paneer would flood
    the market with a fresh listing every tick."""
    rid = kitchen["restaurant"].id
    await store.store_orders(
        db_session,
        rid,
        [
            _order(f"pbm-{n}", "PANEER_BUTTER_MASALA", "14", TODAY - timedelta(days=n))
            for n in range(1, 15)
        ],
    )
    await store.rebuild_usage(
        db_session, rid, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
    )
    await _stock(db_session, kitchen, "paneer", "30", TODAY + timedelta(days=1))

    first = await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)
    second = await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)
    third = await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)

    assert first.emitted == 1
    assert second.emitted == 0 and second.duplicates == 1
    assert third.emitted == 0

    rows = (
        (await db_session.execute(select(Signal).where(Signal.restaurant_id == rid)))
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_healthy_kitchen_emits_nothing(db_session, kitchen, book):
    rid = kitchen["restaurant"].id
    await store.store_orders(
        db_session,
        rid,
        [
            _order(f"jr-{n}", "JEERA_RICE", "10", TODAY - timedelta(days=n))
            for n in range(1, 15)
        ],
    )
    await store.rebuild_usage(
        db_session, rid, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
    )
    # basmati: 0.150 * 10 = 1.5/day. 20kg -> ~13 days cover, expires in 300.
    await _stock(db_session, kitchen, "basmati_rice", "20", TODAY + timedelta(days=300))

    result = await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)
    assert result.emitted == 0


async def test_signal_rows_carry_the_numbers_that_justified_them(
    db_session, kitchen, book
):
    """The audit trail is a product feature. A signal that cannot explain
    itself is not much use next to an agent's reasoning on the dashboard."""
    rid = kitchen["restaurant"].id
    await store.store_orders(
        db_session,
        rid,
        [
            _order(f"pbm-{n}", "PANEER_BUTTER_MASALA", "14", TODAY - timedelta(days=n))
            for n in range(1, 15)
        ],
    )
    await store.rebuild_usage(
        db_session, rid, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
    )
    await _stock(db_session, kitchen, "paneer", "30", TODAY + timedelta(days=1))

    await tick.tick_restaurant(db_session, rid, today=TODAY, book=book)

    row = (
        await db_session.execute(select(Signal).where(Signal.restaurant_id == rid))
    ).scalar_one()
    assert row.kind == "SURPLUS"
    assert row.days_of_life == D("1.00")
    assert row.days_of_cover > D("10")
    assert row.qty > 0


# ==========================================================================
# How many days are we averaging over?
#
# ⚠️ THIS IS THE NUMBER THE WHOLE BRAIN RESTS ON. Six places read it, and a
# wrong daily-usage figure inverts every decision: days of cover, shortage,
# surplus, and what an agent will pay.
# ==========================================================================


async def _usage(db_session, kitchen, book, days_ago_list, qty="28"):
    """Store one order per listed day, then roll usage up."""
    orders = [
        _order(f"o-{n}", "PANEER_BUTTER_MASALA", qty, TODAY - timedelta(days=n))
        for n in days_ago_list
    ]
    await store.store_orders(db_session, kitchen["restaurant"].id, orders)
    await store.rebuild_usage(
        db_session,
        kitchen["restaurant"].id,
        book=book,
        since=datetime(2020, 1, 1, tzinfo=UTC),
    )
    return await store.usage_rates(db_session, kitchen["restaurant"].id, today=TODAY)


async def test_a_long_history_is_averaged_over_the_full_window(
    db_session, kitchen, book
):
    """THE REGRESSION THAT MATTERS. Every seeded kitchen holds 90 days of
    orders, so the span is still the full 14-day window and their numbers must
    not move by a hair."""
    rates = await _usage(db_session, kitchen, book, range(1, 31))
    paneer = kitchen["items"]["paneer"].id
    # 14 days inside the window, 0.15kg of paneer per dish, 28 dishes a day.
    assert rates[paneer] == D("4.200")


async def test_one_day_of_history_is_not_divided_by_fourteen(db_session, kitchen, book):
    """THE BUG. A kitchen that connected a real till yesterday has one day of
    sales. Dividing it by 14 reported a fourteenth of the truth — so nothing
    ever looked short and everything looked like surplus."""
    rates = await _usage(db_session, kitchen, book, [1])
    paneer = kitchen["items"]["paneer"].id
    assert rates[paneer] == D("4.200"), "one day of sales is one day's rate"


async def test_a_quiet_day_inside_the_span_still_counts_as_zero(
    db_session, kitchen, book
):
    """The existing behaviour, which must survive the fix. Sales four days ago
    and yesterday means four days of being watched — the three quiet ones are
    real days on which nothing was used."""
    rates = await _usage(db_session, kitchen, book, [4, 1])
    paneer = kitchen["items"]["paneer"].id
    # 2 days x 4.2 spread over a 4-day span.
    assert rates[paneer] == D("2.100")


async def test_sales_only_from_today_still_produce_a_rate(db_session, kitchen, book):
    """The window ends YESTERDAY, because today is a half-finished day. But if
    today is all there is, reporting zero would tell someone who just pasted a
    Square key that their sales did not arrive."""
    rates = await _usage(db_session, kitchen, book, [0])
    paneer = kitchen["items"]["paneer"].id
    assert rates.get(paneer) == D("4.200")


async def test_a_kitchen_with_no_sales_at_all_has_no_rates(db_session, kitchen, book):
    rates = await _usage(db_session, kitchen, book, [])
    assert rates == {}
