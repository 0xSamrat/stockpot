"""Reference prices and the bid maths.

No model is involved in any of this, deliberately. A judge asking "how does it
decide the price?" gets the discount curve, not a shrug — and free text typed
into judge mode can never move a number.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.brain.pricing import (
    EXPIRED_DISCOUNT,
    bid_price_minor,
    default_reference_prices,
    shortage_walkaway_minor,
    spoilage_fraction,
    surplus_reserve_minor,
)
from app.brain.recipes import default_recipe_book

D = Decimal


def test_every_recipe_ingredient_has_a_price():
    """Otherwise an agent meets an item it cannot value and abstains for a
    reason nobody can see."""
    prices = default_reference_prices()
    missing = [s for s in default_recipe_book().item_skus if prices.get(s) is None]
    assert not missing, f"no reference price for: {missing}"


def test_prices_are_integers_in_minor_units():
    for sku, value in default_reference_prices().prices_minor.items():
        assert isinstance(value, int), f"{sku} is not an integer"
        assert value > 0


# ==========================================================================
# The discount curve
# ==========================================================================


@pytest.mark.parametrize(
    ("days", "expected"),
    [(10, "0.70"), (3, "0.70"), (2, "0.55"), (1, "0.40")],
)
def test_discount_deepens_as_spoilage_approaches(days, expected):
    assert spoilage_fraction(days) == D(expected)


def test_already_expired_is_worth_least():
    assert spoilage_fraction(0) == EXPIRED_DISCOUNT
    assert spoilage_fraction(-3) == EXPIRED_DISCOUNT


def test_no_expiry_means_no_discount():
    assert spoilage_fraction(None) == D("1.00")


def test_the_curve_never_goes_back_up():
    """Monotonic. A lot with less life left can never be worth more."""
    values = [spoilage_fraction(d) for d in range(10, -2, -1)]
    assert values == sorted(values, reverse=True)


# ==========================================================================
# Reserves and walk-away prices
# ==========================================================================


def test_a_spoiling_lot_is_priced_below_a_healthy_one():
    fresh = surplus_reserve_minor("paneer", D("15"), 10)
    dying = surplus_reserve_minor("paneer", D("15"), 1)
    assert dying < fresh


def test_the_spec_example_prices_sensibly():
    """15kg paneer at Rs320/kg = Rs4,800 fresh. One day left -> 40% = Rs1,920."""
    assert surplus_reserve_minor("paneer", D("15"), 1) == 192_000


def test_a_buyer_short_of_stock_will_pay_a_premium():
    walkaway = shortage_walkaway_minor("paneer", D("15"))
    assert walkaway == 552_000  # 32000 * 15 * 1.15


def test_an_unknown_item_prices_to_nothing_rather_than_guessing():
    assert surplus_reserve_minor("saffron", D("1"), 5) is None
    assert shortage_walkaway_minor("saffron", D("1")) is None
    assert (
        bid_price_minor(kind="SURPLUS", sku="saffron", qty=D("1"), reserve_minor=1000)
        is None
    )


# ==========================================================================
# Bidding — the rules that must never be broken
# ==========================================================================


def test_a_surplus_bid_never_falls_below_the_sellers_floor():
    for eagerness in ("0", "0.25", "0.5", "0.75", "1"):
        bid = bid_price_minor(
            kind="SURPLUS",
            sku="paneer",
            qty=D("15"),
            reserve_minor=192_000,
            days_of_life=1,
            eagerness=D(eagerness),
        )
        assert bid >= 192_000, f"bid {bid} undercuts the reserve at {eagerness}"


def test_a_shortage_bid_never_exceeds_the_buyers_walkaway():
    """This is the mandate cap. Exceeding it would be refused by Visa anyway,
    but it must never be attempted."""
    for eagerness in ("0", "0.25", "0.5", "0.75", "1"):
        bid = bid_price_minor(
            kind="SHORTAGE",
            sku="paneer",
            qty=D("15"),
            reserve_minor=552_000,
            eagerness=D(eagerness),
        )
        assert bid <= 552_000, f"bid {bid} exceeds the walk-away at {eagerness}"


def test_eagerness_makes_agents_bid_differently():
    """Six identical bids is a dull twenty seconds of demo."""
    bids = {
        bid_price_minor(
            kind="SURPLUS",
            sku="paneer",
            qty=D("15"),
            reserve_minor=192_000,
            days_of_life=2,
            eagerness=D(e),
        )
        for e in ("0", "0.2", "0.4", "0.6", "0.8", "1")
    }
    assert len(bids) >= 5, "agents are all bidding the same number"


def test_a_keener_buyer_bids_more_in_an_ascending_auction():
    calm = bid_price_minor(
        kind="SURPLUS",
        sku="paneer",
        qty=D("15"),
        reserve_minor=192_000,
        days_of_life=3,
        eagerness=D("0.1"),
    )
    keen = bid_price_minor(
        kind="SURPLUS",
        sku="paneer",
        qty=D("15"),
        reserve_minor=192_000,
        days_of_life=3,
        eagerness=D("0.9"),
    )
    assert keen > calm


def test_a_keener_seller_undercuts_more_in_a_descending_auction():
    """SHORTAGE runs the other way — the lowest bid wins, so eagerness means
    going lower, not higher. Getting this backwards would quietly hand every
    shortage auction to the least interested seller."""
    calm = bid_price_minor(
        kind="SHORTAGE",
        sku="paneer",
        qty=D("15"),
        reserve_minor=552_000,
        eagerness=D("0.1"),
    )
    keen = bid_price_minor(
        kind="SHORTAGE",
        sku="paneer",
        qty=D("15"),
        reserve_minor=552_000,
        eagerness=D("0.9"),
    )
    assert keen < calm


def test_eagerness_outside_zero_to_one_is_clamped_not_trusted():
    """An agent personality is data. It must not be able to push a bid outside
    the legal range by being set to something silly."""
    bid = bid_price_minor(
        kind="SHORTAGE",
        sku="paneer",
        qty=D("15"),
        reserve_minor=552_000,
        eagerness=D("99"),
    )
    assert 0 < bid <= 552_000


def test_bids_are_whole_minor_units():
    bid = bid_price_minor(
        kind="SURPLUS",
        sku="paneer",
        qty=D("15"),
        reserve_minor=192_000,
        days_of_life=2,
        eagerness=D("0.333"),
    )
    assert isinstance(bid, int)


def test_pricing_is_deterministic():
    """Same inputs, same bid — every time. The exchange depends on it."""
    kw = dict(
        kind="SURPLUS",
        sku="paneer",
        qty=D("15"),
        reserve_minor=192_000,
        days_of_life=2,
        eagerness=D("0.5"),
    )
    assert len({bid_price_minor(**kw) for _ in range(20)}) == 1
