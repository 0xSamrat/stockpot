"""P2-01 — the fake POS.

Determinism is the property under test. If the same account and window can
return different orders on two runs, then every downstream assertion about
usage, signals and listings becomes flaky, and a demo re-run stops looking
like the one that was rehearsed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.brain.recipes import default_recipe_book
from app.clients.inventory import InventorySource
from app.clients.inventory.fake import FakeInventorySource, days_of_life


async def test_it_satisfies_the_interface():
    """If this ever fails, the Square adapter and the fake have drifted apart
    and nothing that swaps them can be trusted."""
    assert isinstance(FakeInventorySource(), InventorySource)


async def test_the_same_question_gets_the_same_answer_twice():
    src = FakeInventorySource()
    since = datetime.now(UTC) - timedelta(days=10)

    first = await src.get_orders("acct-1", since)
    second = await src.get_orders("acct-1", since)

    assert [o.provider_order_id for o in first] == [o.provider_order_id for o in second]
    assert [(line.dish_sku, line.qty) for o in first for line in o.lines] == [
        (line.dish_sku, line.qty) for o in second for line in o.lines
    ]


async def test_two_kitchens_do_not_sell_the_same_thing():
    """Six identical restaurants would never trade with each other — there has
    to be a surplus somewhere and a shortage somewhere else."""
    src = FakeInventorySource()
    since = datetime.now(UTC) - timedelta(days=10)

    a = await src.get_orders("cafe-alpha", since)
    b = await src.get_orders("cafe-bravo", since)

    def sold(orders):
        return [(line.dish_sku, line.qty) for o in orders for line in o.lines]

    assert sold(a) != sold(b)


async def test_every_dish_sold_has_a_recipe():
    """A dish with no recipe contributes no ingredient usage, so it would sell
    all day and never move a single number on the dashboard."""
    book = default_recipe_book()
    src = FakeInventorySource()
    orders = await src.get_orders("acct-1", datetime.now(UTC) - timedelta(days=5))

    for order in orders:
        for line in order.lines:
            assert book.ingredients_for(line.dish_sku), line.dish_sku


async def test_stock_covers_every_ingredient_and_is_never_negative():
    src = FakeInventorySource()
    book = default_recipe_book()
    levels = await src.get_stock("acct-1")

    assert {level.sku for level in levels} == set(book.units)
    assert all(level.qty >= 0 for level in levels)
    assert all(level.unit == book.units[level.sku] for level in levels)


async def test_something_is_always_close_to_spoiling():
    """The brain needs something to notice. A fake where everything has a month
    left produces a demo where nothing ever happens."""
    src = FakeInventorySource()
    levels = await src.get_stock("cafe-alpha")
    life = days_of_life(levels)

    assert min(life.values()) <= 2, life


async def test_days_of_life_takes_the_earliest_lot():
    """20kg going off tomorrow and 20kg going off next month is a problem
    tomorrow, not next month."""
    from datetime import date

    from app.clients.inventory.base import StockLevel

    today = date(2026, 8, 1)
    levels = [
        StockLevel(
            sku="paneer", qty=Decimal(20), unit="kg", expires_on=date(2026, 9, 1)
        ),
        StockLevel(
            sku="paneer", qty=Decimal(20), unit="kg", expires_on=date(2026, 8, 2)
        ),
    ]
    assert days_of_life(levels, today=today) == {"paneer": 1}


async def test_asking_for_the_future_returns_nothing():
    src = FakeInventorySource()
    assert await src.get_orders("acct-1", datetime.now(UTC) + timedelta(days=3)) == []


async def test_order_ids_are_stable_so_a_replay_cannot_double_count():
    """`orders_raw` is unique on (restaurant, provider_order_id). If the fake
    minted a fresh id each run, re-syncing would double every number."""
    src = FakeInventorySource()
    since = datetime.now(UTC) - timedelta(days=3)
    ids = [o.provider_order_id for o in await src.get_orders("acct-1", since)]

    assert len(ids) == len(set(ids))
    assert ids == [o.provider_order_id for o in await src.get_orders("acct-1", since)]
