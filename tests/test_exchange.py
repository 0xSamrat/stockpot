"""P4-01, P4-02, P4-03 — the deterministic exchange.

Rules come from docs/00-SPEC.md, not from the implementation:

    SURPLUS   seller posts, buyers bid, ASCENDING  — highest wins
              reserve_minor is a FLOOR
    SHORTAGE  buyer posts, sellers bid, DESCENDING — lowest wins
              reserve_minor is a CEILING (the walk-away price)

P4-03 acceptance: identical inputs always produce an identical winner.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.exchange.bidding import (
    BidView,
    ListingKind,
    ListingView,
    Rejection,
    validate_bid,
)
from app.exchange.clearing import (
    clear,
    rank_bids,
    settlement_amount_minor,
)
from app.exchange.state import (
    AlreadyInState,
    IllegalTransition,
    ListingStatus,
    can_transition,
    is_terminal,
    transition,
)

D = Decimal
T0 = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
CLOSES = T0 + timedelta(seconds=30)


def _listing(
    kind: ListingKind = ListingKind.SURPLUS,
    *,
    reserve: int = 100_000,
    qty: str = "15",
    status: ListingStatus = ListingStatus.OPEN,
    owner: str = "seller-1",
) -> ListingView:
    return ListingView(
        listing_id="L1",
        restaurant_id=owner,
        kind=kind,
        status=status,
        qty=D(qty),
        unit="kg",
        reserve_minor=reserve,
        currency="INR",
        closes_at=CLOSES,
    )


def _bid(
    rid: str,
    price: int,
    *,
    at: datetime = T0,
    qty: str = "15",
    currency: str = "INR",
) -> BidView:
    return BidView(
        bid_id=f"B-{rid}-{price}",
        listing_id="L1",
        restaurant_id=rid,
        price_minor=price,
        currency=currency,
        qty=D(qty),
        created_at=at,
    )


# ==========================================================================
# P4-01 — state machine
# ==========================================================================


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ListingStatus.OPEN, ListingStatus.CLOSED),
        (ListingStatus.OPEN, ListingStatus.EXPIRED),
        (ListingStatus.OPEN, ListingStatus.CANCELLED),
        (ListingStatus.CLOSED, ListingStatus.SETTLED),
        (ListingStatus.CLOSED, ListingStatus.CANCELLED),
    ],
)
def test_legal_transitions(current, target):
    assert transition(current, target) is target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ListingStatus.OPEN, ListingStatus.SETTLED),  # cannot skip closed
        (ListingStatus.CLOSED, ListingStatus.OPEN),  # cannot reopen
        (ListingStatus.CLOSED, ListingStatus.EXPIRED),
        (ListingStatus.SETTLED, ListingStatus.CANCELLED),
        (ListingStatus.EXPIRED, ListingStatus.CLOSED),
        (ListingStatus.CANCELLED, ListingStatus.OPEN),
    ],
)
def test_illegal_transitions_raise_a_typed_error(current, target):
    with pytest.raises(IllegalTransition):
        transition(current, target)


def test_reclosing_raises_already_in_state_not_illegal_transition():
    """The scheduler's ZRANGEBYSCORE/ZREM is not atomic and P11-06 restarts it
    mid-auction, so a double close WILL happen. It must be distinguishable
    from a real bug so the worker can swallow one and surface the other."""
    with pytest.raises(AlreadyInState):
        transition(ListingStatus.CLOSED, ListingStatus.CLOSED)


def test_already_in_state_is_catchable_as_a_transition_error():
    from app.exchange.state import TransitionError

    with pytest.raises(TransitionError):
        transition(ListingStatus.SETTLED, ListingStatus.SETTLED)


@pytest.mark.parametrize(
    "status",
    [ListingStatus.SETTLED, ListingStatus.EXPIRED, ListingStatus.CANCELLED],
)
def test_terminal_states_go_nowhere(status):
    assert is_terminal(status)
    for target in ListingStatus:
        assert not can_transition(status, target)


# ==========================================================================
# P4-02 — bid validation. Every rule has a failing-path test.
# ==========================================================================


def test_a_good_bid_is_accepted():
    assert validate_bid(_listing(), _bid("buyer-1", 120_000), now=T0).ok


def test_cannot_bid_on_a_closed_listing():
    v = validate_bid(
        _listing(status=ListingStatus.CLOSED), _bid("buyer-1", 120_000), now=T0
    )
    assert v.rejection is Rejection.LISTING_NOT_OPEN


def test_cannot_bid_after_the_window_shuts():
    v = validate_bid(_listing(), _bid("buyer-1", 120_000), now=CLOSES)
    assert v.rejection is Rejection.WINDOW_CLOSED


def test_cannot_bid_on_your_own_listing():
    v = validate_bid(_listing(owner="r9"), _bid("r9", 120_000), now=T0)
    assert v.rejection is Rejection.OWN_LISTING


def test_surplus_bid_below_the_reserve_floor_is_refused():
    v = validate_bid(
        _listing(ListingKind.SURPLUS, reserve=100_000),
        _bid("buyer-1", 99_999),
        now=T0,
    )
    assert v.rejection is Rejection.BELOW_RESERVE


def test_shortage_bid_above_the_walkaway_ceiling_is_refused():
    """reserve_minor means the OPPOSITE thing here. This is the rule that is
    easiest to get backwards and most expensive when you do."""
    v = validate_bid(
        _listing(ListingKind.SHORTAGE, reserve=140_000),
        _bid("seller-2", 140_001),
        now=T0,
    )
    assert v.rejection is Rejection.ABOVE_CAP


def test_shortage_bid_exactly_at_the_ceiling_is_allowed():
    v = validate_bid(
        _listing(ListingKind.SHORTAGE, reserve=140_000),
        _bid("seller-2", 140_000),
        now=T0,
    )
    assert v.ok


def test_surplus_bid_exactly_at_the_floor_is_allowed():
    v = validate_bid(
        _listing(ListingKind.SURPLUS, reserve=100_000),
        _bid("buyer-1", 100_000),
        now=T0,
    )
    assert v.ok


@pytest.mark.parametrize("price", [0, -1])
def test_non_positive_price_is_refused(price):
    v = validate_bid(_listing(reserve=1), _bid("buyer-1", price), now=T0)
    assert v.rejection is Rejection.NON_POSITIVE_PRICE


def test_non_positive_quantity_is_refused():
    v = validate_bid(_listing(), _bid("buyer-1", 120_000, qty="0"), now=T0)
    assert v.rejection is Rejection.NON_POSITIVE_QTY


def test_cannot_bid_for_more_than_is_listed():
    v = validate_bid(_listing(qty="15"), _bid("buyer-1", 120_000, qty="16"), now=T0)
    assert v.rejection is Rejection.QTY_EXCEEDS_LISTING


def test_currency_must_match():
    v = validate_bid(_listing(), _bid("buyer-1", 120_000, currency="USD"), now=T0)
    assert v.rejection is Rejection.CURRENCY_MISMATCH


def test_raising_a_surplus_bid_is_allowed():
    existing = _bid("buyer-1", 110_000)
    v = validate_bid(
        _listing(ListingKind.SURPLUS),
        _bid("buyer-1", 120_000),
        now=T0,
        existing_live_bid=existing,
    )
    assert v.ok


def test_walking_your_own_surplus_bid_backwards_is_refused():
    existing = _bid("buyer-1", 120_000)
    v = validate_bid(
        _listing(ListingKind.SURPLUS),
        _bid("buyer-1", 110_000),
        now=T0,
        existing_live_bid=existing,
    )
    assert v.rejection is Rejection.NOT_AN_IMPROVEMENT


def test_improvement_means_lower_in_a_shortage_auction():
    listing = _listing(ListingKind.SHORTAGE, reserve=140_000)
    existing = _bid("seller-2", 130_000)
    assert validate_bid(
        listing, _bid("seller-2", 120_000), now=T0, existing_live_bid=existing
    ).ok
    assert (
        validate_bid(
            listing, _bid("seller-2", 135_000), now=T0, existing_live_bid=existing
        ).rejection
        is Rejection.NOT_AN_IMPROVEMENT
    )


def test_rejections_carry_a_human_reason_for_the_dashboard():
    v = validate_bid(_listing(owner="r9"), _bid("r9", 120_000), now=T0)
    assert "your own listing" in v.reason


# ==========================================================================
# P4-03 — clearing
# ==========================================================================


def test_surplus_clears_to_the_highest_bid():
    listing = _listing(ListingKind.SURPLUS, reserve=100_000)
    bids = [_bid("a", 110_000), _bid("b", 130_000), _bid("c", 120_000)]
    result = clear(listing, bids)
    assert result.cleared
    assert result.winner.restaurant_id == "b"
    assert result.winning_price_minor == 130_000


def test_shortage_clears_to_the_lowest_bid():
    listing = _listing(ListingKind.SHORTAGE, reserve=140_000)
    bids = [_bid("a", 130_000), _bid("b", 110_000), _bid("c", 120_000)]
    result = clear(listing, bids)
    assert result.winner.restaurant_id == "b"
    assert result.winning_price_minor == 110_000


def test_tie_on_price_goes_to_the_earliest_bid():
    listing = _listing(ListingKind.SURPLUS)
    late = _bid("a", 130_000, at=T0 + timedelta(seconds=5))
    early = _bid("b", 130_000, at=T0)
    assert clear(listing, [late, early]).winner.restaurant_id == "b"


def test_tie_on_price_and_time_goes_to_the_lowest_restaurant_id():
    listing = _listing(ListingKind.SURPLUS)
    bids = [_bid("zeta", 130_000), _bid("alpha", 130_000)]
    assert clear(listing, bids).winner.restaurant_id == "alpha"


def test_bids_below_a_surplus_reserve_cannot_win():
    listing = _listing(ListingKind.SURPLUS, reserve=125_000)
    result = clear(listing, [_bid("a", 120_000), _bid("b", 130_000)])
    assert result.winner.restaurant_id == "b"
    assert len(result.ranked) == 1


def test_bids_above_a_shortage_ceiling_cannot_win():
    """Last line of defence. Even if a bid slipped past validation, it must
    not be able to win — this is the gate before money is committed."""
    listing = _listing(ListingKind.SHORTAGE, reserve=120_000)
    result = clear(listing, [_bid("a", 130_000)])
    assert not result.cleared
    assert result.reason == "no_eligible_bids"


def test_a_listing_with_no_bids_does_not_clear():
    """P4-05: it must reach a resolved state, not hang."""
    result = clear(_listing(), [])
    assert not result.cleared
    assert result.winner is None
    assert result.reason == "no_bids"


def test_you_cannot_win_your_own_listing():
    listing = _listing(ListingKind.SURPLUS, owner="r9", reserve=1)
    assert not clear(listing, [_bid("r9", 500_000)]).cleared


def test_identical_inputs_always_produce_an_identical_winner():
    """The P4-03 acceptance test. Every ordering of the same bids must give
    the same winner — results cannot depend on database row order."""
    listing = _listing(ListingKind.SURPLUS, reserve=100_000)
    bids = [
        _bid("a", 130_000, at=T0),
        _bid("b", 130_000, at=T0),
        _bid("c", 120_000, at=T0 + timedelta(seconds=1)),
        _bid("d", 130_000, at=T0 - timedelta(seconds=1)),
    ]
    winners = {
        clear(listing, list(order)).winner.restaurant_id
        for order in itertools.permutations(bids)
    }
    assert winners == {"d"}  # earliest of the three top-priced bids


def test_ranking_is_a_total_order_with_no_ambiguity():
    listing = _listing(ListingKind.SURPLUS, reserve=1)
    bids = [_bid("b", 100), _bid("a", 100), _bid("c", 200)]
    ranked = rank_bids(listing.kind, bids)
    assert [b.restaurant_id for b in ranked] == ["c", "a", "b"]


# ==========================================================================
# P6-04 — partial accept. Cap is a ceiling, not a price.
# ==========================================================================


def test_the_spec_example_fifteen_kilos_authorised_twelve_delivered():
    """docs/00-SPEC.md: approved Rs1,400, only 12 of 15kg usable -> Rs1,120."""
    assert settlement_amount_minor(140_000, D("15"), D("12")) == 112_000


def test_full_acceptance_charges_the_full_winning_price():
    assert settlement_amount_minor(140_000, D("15"), D("15")) == 140_000


def test_rejecting_everything_charges_nothing():
    assert settlement_amount_minor(140_000, D("15"), D("0")) == 0


def test_settlement_can_never_exceed_the_winning_price():
    """Even if someone confirms more than was listed. This is what keeps the
    charge under the mandate cap, which is the whole safety claim."""
    assert settlement_amount_minor(140_000, D("15"), D("99")) == 140_000


def test_rounding_favours_the_buyer():
    """1/3 of 100000 is 33333.33 — charge 33333, never 33334."""
    assert settlement_amount_minor(100_000, D("3"), D("1")) == 33_333


def test_zero_quantity_listing_charges_nothing_rather_than_dividing_by_zero():
    assert settlement_amount_minor(140_000, D("0"), D("5")) == 0
