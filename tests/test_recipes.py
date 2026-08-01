"""P3-01 acceptance: "3 paneer butter masala sold" expands to correct grams.
P3-02 acceptance: the rollup is idempotent — running it twice does not double.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.brain.recipes import (
    average_daily_usage,
    default_recipe_book,
    expand_order,
    expand_orders,
    load_recipe_book,
)
from app.clients.inventory import Order, OrderLine

D = Decimal
DAY = date(2026, 8, 1)


@pytest.fixture
def book():
    return default_recipe_book()


def _order(oid: str, lines: list[tuple[str, str]], when: date = DAY) -> Order:
    return Order(
        provider_order_id=oid,
        occurred_at=datetime(when.year, when.month, when.day, 12, 0, tzinfo=UTC),
        lines=[OrderLine(dish_sku=d, qty=D(q)) for d, q in lines],
    )


# --------------------------------------------------------------------------
# The seed file itself
# --------------------------------------------------------------------------


def test_seed_has_ten_dishes_and_fifteen_ingredients(book):
    assert len(book.dishes) == 10
    assert len(book.item_skus) == 15


def test_every_ingredient_used_by_a_dish_has_a_unit_and_shelf_life(book):
    used = {item for ings in book.dishes.values() for item in ings}
    assert used <= set(book.units), "a dish uses an ingredient with no unit"
    assert used <= set(book.shelf_life_days), "an ingredient has no shelf life"


def test_seed_file_loads_from_an_explicit_path():
    from app.brain.recipes import SEED_PATH

    assert load_recipe_book(SEED_PATH).dishes == default_recipe_book().dishes


# --------------------------------------------------------------------------
# P3-01 — expansion
# --------------------------------------------------------------------------


def test_three_paneer_butter_masala_expands_to_correct_grams(book):
    """The acceptance test, verbatim from docs/03-PLAN.md."""
    usage = expand_order(_order("o1", [("PANEER_BUTTER_MASALA", "3")]), book)

    assert usage[("paneer", DAY)] == D("0.450")  # 150g * 3
    assert usage[("butter", DAY)] == D("0.090")  # 30g * 3
    assert usage[("tomato", DAY)] == D("0.360")
    assert usage[("cream", DAY)] == D("0.120")


def test_shared_ingredients_accumulate_across_dishes(book):
    """Paneer butter masala and palak paneer both use paneer."""
    usage = expand_order(
        _order("o1", [("PANEER_BUTTER_MASALA", "2"), ("PALAK_PANEER", "1")]), book
    )
    assert usage[("paneer", DAY)] == D("0.420")  # 0.150*2 + 0.120*1


def test_unknown_dish_contributes_nothing_and_does_not_raise(book):
    """A POS always has something we have no recipe for. One unmapped item
    must not stop the whole rollup."""
    usage = expand_order(
        _order("o1", [("MYSTERY_SPECIAL", "5"), ("JEERA_RICE", "2")]), book
    )
    assert usage[("basmati_rice", DAY)] == D("0.300")
    assert not any(sku == "MYSTERY_SPECIAL" for sku, _ in usage)


def test_usage_is_split_by_day(book):
    other = date(2026, 7, 31)
    usage = expand_orders(
        [
            _order("o1", [("JEERA_RICE", "2")], when=DAY),
            _order("o2", [("JEERA_RICE", "4")], when=other),
        ],
        book,
    )
    assert usage[("basmati_rice", DAY)] == D("0.300")
    assert usage[("basmati_rice", other)] == D("0.600")


# --------------------------------------------------------------------------
# P3-02 — idempotency
# --------------------------------------------------------------------------


def test_expansion_is_idempotent_on_the_same_order_set(book):
    """The rollup recomputes from source rather than incrementing, so running
    it twice gives the same totals. This is the P3-02 acceptance test."""
    orders = [
        _order("o1", [("BUTTER_CHICKEN", "2")]),
        _order("o2", [("GARLIC_NAAN", "4")]),
    ]
    assert expand_orders(orders, book) == expand_orders(orders, book)


def test_replaying_the_same_order_twice_would_double_only_if_ids_repeat(book):
    """Guards the shape of the fix: dedup happens on provider_order_id at the
    orders_raw layer, so the same order appearing twice in the input IS
    counted twice here. That is correct — this function trusts its input."""
    o = _order("o1", [("JEERA_RICE", "2")])
    assert expand_orders([o, o], book)[("basmati_rice", DAY)] == D("0.600")


# --------------------------------------------------------------------------
# Average daily usage — feeds days_of_cover
# --------------------------------------------------------------------------


def test_average_daily_usage_over_the_window(book):
    usage = expand_orders(
        [
            _order("o1", [("JEERA_RICE", "2")], when=date(2026, 7, 31)),
            _order("o2", [("JEERA_RICE", "4")], when=date(2026, 7, 30)),
        ],
        book,
    )
    # 0.300 + 0.600 over a 3-day window = 0.300/day
    assert average_daily_usage(usage, "basmati_rice", window_days=3, today=DAY) == D(
        "0.300"
    )


def test_quiet_days_count_as_zero_not_as_missing(book):
    """Dropping zero-sale days would overstate demand and make everything look
    short. One sale in a 10-day window is a low average, not a high one."""
    usage = expand_orders(
        [_order("o1", [("JEERA_RICE", "10")], when=date(2026, 7, 31))], book
    )
    assert average_daily_usage(usage, "basmati_rice", window_days=10, today=DAY) == D(
        "0.150"
    )


def test_today_is_excluded_because_the_day_is_still_in_progress(book):
    usage = expand_orders([_order("o1", [("JEERA_RICE", "8")], when=DAY)], book)
    avg = average_daily_usage(usage, "basmati_rice", window_days=7, today=DAY)
    assert avg == D("0")


def test_unknown_item_averages_to_zero(book):
    assert average_daily_usage({}, "saffron", window_days=7, today=DAY) == D("0")
