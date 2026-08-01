"""Parcel sizing — pure arithmetic, so it is tested exhaustively.

The guarantee that matters most is
`test_parcels_always_sum_to_the_original_quantity`. If splitting ever invents
or loses food, the market is trading fiction and every downstream number is
wrong.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.brain.parcels import (
    MAX_PARCELS,
    MIN_PARCEL_QTY,
    buyer_capacity,
    plan_parcels,
)

D = Decimal


# ==========================================================================
# Capacity
# ==========================================================================


def test_capacity_is_usage_times_shelf_life_with_headroom():
    """6kg/day for 2 days is 12kg in theory, but parcels leave a margin —
    nobody plans to use the very last gram on the last day, and a parcel with
    no slack is refused by every careful kitchen."""
    from app.brain.parcels import PARCEL_SAFETY

    assert buyer_capacity(D("6"), 2) == (D("12") * PARCEL_SAFETY).quantize(D("0.001"))
    assert buyer_capacity(D("6"), 2) < D("12")


def test_no_expiry_means_no_ceiling():
    assert buyer_capacity(D("6"), None) is None


@pytest.mark.parametrize("days", [0, -1])
def test_expired_food_has_no_capacity(days):
    assert buyer_capacity(D("6"), days) is None


def test_a_kitchen_that_never_uses_it_has_no_capacity():
    assert buyer_capacity(D("0"), 5) is None


# ==========================================================================
# THE guarantee — no food invented or lost
# ==========================================================================


@pytest.mark.parametrize(
    ("total", "usage", "life"),
    [
        ("28.2", "6", 1),
        ("30", "6", 2),
        ("100", "1.5", 3),
        ("7.001", "2", 1),
        ("13", "3", 1),
        ("999", "10", 5),
        ("2.5", "0.5", 2),
    ],
)
def test_parcels_plus_unsellable_always_sum_to_the_original(total, usage, life):
    plan = plan_parcels(D(total), typical_daily_usage=D(usage), days_of_life=life)
    assert plan.listed_qty + plan.unsellable == D(total), (
        f"{total} -> listed {plan.listed_qty} + unsellable {plan.unsellable}"
    )


@pytest.mark.parametrize(
    ("total", "usage", "life"),
    [("28.2", "6", 1), ("60", "6", 1), ("100", "1.5", 3), ("30", "6", 2)],
)
def test_no_parcel_exceeds_what_one_kitchen_can_eat_in_time(total, usage, life):
    """The bug that made the first version useless: capping the parcel COUNT
    produced 10kg parcels for a 6kg appetite, and drew zero bids."""
    plan = plan_parcels(D(total), typical_daily_usage=D(usage), days_of_life=life)
    assert plan.buyer_capacity is not None
    for q in plan.quantities:
        assert q <= plan.buyer_capacity, (
            f"parcel of {q} exceeds a buyer's {plan.buyer_capacity} capacity"
        )


def test_a_lot_bigger_than_the_whole_market_reports_the_unsellable_part():
    """Six kitchens, each able to take 5.1kg of one-day-old paneer, can absorb
    30.6kg. The other 29.4kg of a 60kg lot genuinely has no buyer in time —
    say so rather than posting auctions that will never clear."""
    plan = plan_parcels(D("60"), typical_daily_usage=D("6"), days_of_life=1)
    assert plan.count == 6
    assert plan.listed_qty == D("30.600")
    assert plan.unsellable == D("29.400")
    assert plan.listed_qty + plan.unsellable == D("60")
    assert "no buyer" in plan.reason


def test_no_parcel_is_below_the_minimum():
    plan = plan_parcels(D("28.2"), typical_daily_usage=D("6"), days_of_life=1)
    assert all(q >= MIN_PARCEL_QTY for q in plan.quantities), plan.quantities


def test_never_more_parcels_than_there_are_buyers():
    plan = plan_parcels(D("10000"), typical_daily_usage=D("1"), days_of_life=1)
    assert plan.count <= MAX_PARCELS


# ==========================================================================
# When NOT to split
# ==========================================================================


def test_a_lot_one_buyer_can_absorb_is_not_split():
    plan = plan_parcels(D("10"), typical_daily_usage=D("6"), days_of_life=2)
    assert not plan.split
    assert plan.quantities == (D("10"),)


def test_nothing_spoiling_is_not_split():
    """No expiry means no urgency, so no reason to spread it around."""
    plan = plan_parcels(D("500"), typical_daily_usage=D("6"), days_of_life=None)
    assert not plan.split
    assert "nothing is spoiling" in plan.reason


def test_a_lot_too_small_to_divide_usefully_stays_whole():
    """Splitting 3kg into six 0.5kg parcels makes six trades nobody will drive
    across town for."""
    plan = plan_parcels(D("3"), typical_daily_usage=D("0.2"), days_of_life=1)
    assert not plan.split
    assert "minimum" in plan.reason


def test_an_empty_lot_produces_nothing():
    assert plan_parcels(D("0"), typical_daily_usage=D("6"), days_of_life=2).count == 0


# ==========================================================================
# The case that started all this
# ==========================================================================


def test_the_lot_that_drew_zero_bids_now_splits():
    """28.2kg with 1 day left, kitchens using 6kg/day. Every agent refused it.
    Each parcel must now be inside one buyer's capacity."""
    plan = plan_parcels(D("28.2"), typical_daily_usage=D("6"), days_of_life=1)

    assert plan.split
    assert plan.buyer_capacity == D("5.100")
    assert plan.listed_qty == D("28.2"), "the whole lot still fits across six"
    assert all(q <= plan.buyer_capacity for q in plan.quantities)


def test_the_remainder_goes_into_the_last_parcel_not_a_stub():
    """30 at 7 capacity is 7/7/7/9, not 7/7/7/7/2. A 2kg stub is a trade
    nobody makes, and it would sit unsold on screen."""
    plan = plan_parcels(D("30"), typical_daily_usage=D("7"), days_of_life=1)
    assert sum(plan.quantities) == D("30")
    assert plan.quantities[-1] >= plan.quantities[0]


def test_splitting_is_deterministic():
    """Same lot, same split, every run — or the demo is not reproducible."""
    kw = dict(typical_daily_usage=D("6"), days_of_life=1)
    plans = {plan_parcels(D("28.2"), **kw).quantities for _ in range(20)}
    assert len(plans) == 1
