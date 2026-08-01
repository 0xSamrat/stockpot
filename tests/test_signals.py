"""P3-03 — the two signals. Table-driven, written before the implementation.

Acceptance from docs/03-PLAN.md: cover zero usage, zero stock, no expiry date,
and both signal boundaries.

Boundaries are exclusive on both rules, and that is deliberate:
    SHORTAGE when cover <  lead_time   (cover == lead_time is fine)
    SURPLUS  when cover >  life        (cover == life means it lasts exactly)
The equality cases are tested explicitly because an off-by-one here either
spams the market or misses the trade.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.brain import SignalInput, SignalKind, days_of_cover, days_of_life, evaluate

TODAY = date(2026, 8, 1)
D = Decimal


def _inp(
    *,
    stock: str,
    usage: str,
    lead: int = 3,
    expiry: date | None = None,
) -> SignalInput:
    return SignalInput(
        sku="paneer",
        unit="kg",
        stock_qty=D(stock),
        avg_daily_usage=D(usage),
        reorder_lead_time_days=lead,
        earliest_expiry=expiry,
        today=TODAY,
    )


# --------------------------------------------------------------------------
# days_of_cover
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stock", "usage", "expected"),
    [
        ("10", "2", D("5")),
        ("0", "2", D("0")),  # zero stock -> zero cover, not an error
        ("7.5", "2.5", D("3")),
        ("1", "3", D("0.333")),
    ],
)
def test_days_of_cover(stock, usage, expected):
    assert days_of_cover(D(stock), D(usage)) == expected


def test_days_of_cover_is_infinite_when_usage_is_zero():
    """Never divide by zero. No usage means cover never runs out."""
    assert days_of_cover(D("10"), D("0")) is None


def test_days_of_cover_zero_stock_and_zero_usage_is_still_infinite():
    assert days_of_cover(D("0"), D("0")) is None


# --------------------------------------------------------------------------
# days_of_life
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expiry", "expected"),
    [
        (date(2026, 8, 4), D("3")),
        (date(2026, 8, 1), D("0")),  # expires today
        (date(2026, 7, 30), D("-2")),  # already expired, stays negative
    ],
)
def test_days_of_life(expiry, expected):
    assert days_of_life(expiry, TODAY) == expected


def test_days_of_life_is_infinite_without_an_expiry_date():
    assert days_of_life(None, TODAY) is None


# --------------------------------------------------------------------------
# SHORTAGE
# --------------------------------------------------------------------------


def test_shortage_when_cover_is_below_lead_time():
    r = evaluate(_inp(stock="4", usage="2", lead=3))  # cover 2 < 3
    assert r.kind is SignalKind.SHORTAGE
    # Enough to cover the lead time: 2/day * 3 days = 6, minus 4 on hand.
    assert r.qty == D("2.000")


def test_no_shortage_when_cover_exactly_equals_lead_time():
    """Boundary. cover == lead_time is covered, not short."""
    r = evaluate(_inp(stock="6", usage="2", lead=3))  # cover 3, lead 3
    assert r.kind is None


def test_zero_stock_is_a_shortage_for_the_whole_lead_time():
    r = evaluate(_inp(stock="0", usage="2", lead=3))
    assert r.kind is SignalKind.SHORTAGE
    assert r.qty == D("6.000")


# --------------------------------------------------------------------------
# SURPLUS
# --------------------------------------------------------------------------


def test_surplus_when_stock_outlives_its_shelf_life():
    # cover 10, life 2 -> you will bin what you cannot eat in 2 days.
    r = evaluate(_inp(stock="20", usage="2", lead=3, expiry=date(2026, 8, 3)))
    assert r.kind is SignalKind.SURPLUS
    # 20 on hand, 2/day for 2 days = 4 usable, 16 doomed.
    assert r.qty == D("16.000")


def test_no_surplus_when_cover_exactly_equals_life():
    """Boundary. It lasts exactly as long as it lives — nothing wasted."""
    r = evaluate(_inp(stock="4", usage="2", lead=1, expiry=date(2026, 8, 3)))
    assert r.kind is None


def test_unused_item_with_an_expiry_is_entirely_surplus():
    """Zero usage: cover is infinite, so anything with an expiry is surplus."""
    r = evaluate(_inp(stock="9", usage="0", expiry=date(2026, 8, 5)))
    assert r.kind is SignalKind.SURPLUS
    assert r.qty == D("9.000")


def test_no_expiry_date_can_never_be_surplus():
    """Life is infinite, so cover can never exceed it. Dead stock is a real
    problem but not an urgent one, and listing it would clutter the market."""
    r = evaluate(_inp(stock="500", usage="0", expiry=None))
    assert r.kind is None


# --------------------------------------------------------------------------
# The overlap the spec never resolved
# --------------------------------------------------------------------------


def test_surplus_wins_when_both_rules_fire():
    """cover 2 < lead 3 (short) AND cover 2 > life 1 (spoiling).

    SURPLUS wins: you cannot sensibly buy more of something you are about to
    throw away. The losing signal is reported, not silently dropped.
    """
    r = evaluate(_inp(stock="4", usage="2", lead=3, expiry=date(2026, 8, 2)))
    assert r.kind is SignalKind.SURPLUS
    assert r.suppressed is SignalKind.SHORTAGE
    assert r.qty == D("2.000")  # 4 on hand - 2/day * 1 day usable
    assert "SHORTAGE" in r.reason


# --------------------------------------------------------------------------
# Noise floor
# --------------------------------------------------------------------------


def test_tiny_surplus_is_not_worth_listing():
    r = evaluate(_inp(stock="4.2", usage="2", lead=1, expiry=date(2026, 8, 3)))
    assert r.kind is None  # 0.2kg surplus is below the floor


def test_min_qty_is_configurable():
    inp = _inp(stock="4.2", usage="2", lead=1, expiry=date(2026, 8, 3))
    r = evaluate(inp, min_qty=Decimal("0.1"))
    assert r.kind is SignalKind.SURPLUS
    assert r.qty == D("0.200")


# --------------------------------------------------------------------------
# Determinism — the exchange depends on it
# --------------------------------------------------------------------------


def test_evaluate_is_deterministic():
    inp = _inp(stock="20", usage="3", lead=3, expiry=date(2026, 8, 3))
    assert evaluate(inp) == evaluate(inp)


def test_no_float_creeps_into_quantities():
    r = evaluate(_inp(stock="10", usage="3", lead=3, expiry=date(2026, 8, 3)))
    assert isinstance(r.qty, Decimal)
    assert isinstance(r.days_of_cover, Decimal)
