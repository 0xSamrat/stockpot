"""How far apart two kitchens are, and whether that is close enough.

The two rules worth the most here:

  * an unknown location must mean "cannot say", never zero — zero would read
    as "same building" and let anything through
  * the shelf-life cap may only ever SHORTEN the distance allowed
"""

from __future__ import annotations

import pytest

from app.brain.distance import (
    Point,
    distance_m,
    point_for,
    shelf_life_cap_m,
    within_reach,
)

# Two real places about 5.2km apart, and one far away.
MG_ROAD = Point(12.9716, 77.5946)
KORAMANGALA = Point(12.9352, 77.6245)
MYSORE = Point(12.2958, 76.6394)  # ~127km from Bengaluru


class TestTheMaths:
    def test_a_known_city_distance(self):
        """London to Paris is published as about 344km."""
        km = distance_m(Point(51.5074, -0.1278), Point(48.8566, 2.3522)) / 1000
        assert 340 < km < 348

    def test_the_same_place_is_zero(self):
        assert distance_m(MG_ROAD, MG_ROAD) == 0

    def test_across_town(self):
        assert 5_000 < distance_m(MG_ROAD, KORAMANGALA) < 5_400

    def test_across_the_state(self):
        assert 120_000 < distance_m(MG_ROAD, MYSORE) < 135_000

    def test_it_does_not_care_which_way_round(self):
        assert distance_m(MG_ROAD, MYSORE) == distance_m(MYSORE, MG_ROAD)

    @pytest.mark.parametrize(
        ("a", "b"), [(MG_ROAD, None), (None, MG_ROAD), (None, None)]
    )
    def test_an_unknown_location_gives_none_not_zero(self, a, b):
        """⚠️ ZERO WOULD MEAN "same building" AND LET ANYTHING THROUGH."""
        assert distance_m(a, b) is None


class TestReadingACoordinate:
    def test_a_real_one_survives(self):
        assert point_for(12.9716, 77.5946) == Point(12.9716, 77.5946)

    @pytest.mark.parametrize(("lat", "lng"), [(None, 77.5), (12.9, None), (None, None)])
    def test_a_missing_half_is_unknown(self, lat, lng):
        assert point_for(lat, lng) is None

    def test_null_island_is_treated_as_unknown(self):
        """(0, 0) is in the Atlantic off Ghana — where every row with a
        defaulted-to-zero coordinate lands. Two unconfigured kitchens must not
        look like next-door neighbours."""
        assert point_for(0, 0) is None

    @pytest.mark.parametrize(("lat", "lng"), [(91, 0), (-91, 0), (0, 181), (0, -181)])
    def test_impossible_coordinates_are_refused(self, lat, lng):
        assert point_for(lat, lng) is None


class TestThePerishableCap:
    @pytest.mark.parametrize(
        ("days", "cap"),
        [(0, 5_000), (1, 5_000), (2, 15_000), (3, 15_000), (4, None), (30, None)],
    )
    def test_the_shorter_the_life_the_shorter_the_trip(self, days, cap):
        assert shelf_life_cap_m(days) == cap

    def test_an_unknown_shelf_life_has_no_opinion(self):
        assert shelf_life_cap_m(None) is None

    def test_it_only_ever_shortens_the_trip(self):
        """⚠️ A CAP, NEVER A WIDENING. A kitchen willing to drive 2km must
        never be talked into driving 10 because the food keeps well."""
        allowed, _, _ = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=2_000,
            buyer_accept_radius_m=2_000,
            days_of_life=30,  # keeps for ever — cap has no opinion
        )
        assert not allowed, "a long shelf life must not widen a 2km radius"


class TestWhetherTheyCanTrade:
    def test_close_enough_for_both(self):
        allowed, metres, why = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=10_000,
            buyer_accept_radius_m=10_000,
        )
        assert allowed
        assert 5_000 < metres < 5_400
        assert "km apart" in why

    def test_too_far_for_both(self):
        allowed, _, why = within_reach(
            seller=MG_ROAD,
            buyer=MYSORE,
            seller_deliver_radius_m=10_000,
            buyer_accept_radius_m=10_000,
        )
        assert not allowed
        assert "further than" in why

    def test_the_stricter_of_the_two_wins(self):
        """⚠️ TWO RADII IS THE WHOLE POINT. The seller will happily drive
        50km; the buyer will not accept food that has travelled more than 1km.
        The buyer's rule has to hold."""
        allowed, _, _ = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=50_000,
            buyer_accept_radius_m=1_000,
        )
        assert not allowed

    def test_and_it_holds_the_other_way_round(self):
        allowed, _, _ = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=1_000,
            buyer_accept_radius_m=50_000,
        )
        assert not allowed

    def test_food_that_dies_tomorrow_does_not_travel(self):
        """Both sides would happily do 20km, but it dies tomorrow."""
        allowed, _, why = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=20_000,
            buyer_accept_radius_m=20_000,
            days_of_life=1,
        )
        assert not allowed
        assert "close to its date" in why

    def test_the_same_food_travels_if_it_keeps(self):
        allowed, _, _ = within_reach(
            seller=MG_ROAD,
            buyer=KORAMANGALA,
            seller_deliver_radius_m=20_000,
            buyer_accept_radius_m=20_000,
            days_of_life=10,
        )
        assert allowed

    @pytest.mark.parametrize(
        ("seller", "buyer"), [(MG_ROAD, None), (None, KORAMANGALA), (None, None)]
    )
    def test_an_unknown_location_is_allowed_and_says_so(self, seller, buyer):
        """⚠️ EVERY KITCHEN HAS AN EMPTY LOCATION TODAY. Refusing would empty
        the market the moment this shipped. It is allowed, and the screens say
        why rather than pretending to know."""
        allowed, metres, why = within_reach(
            seller=seller,
            buyer=buyer,
            seller_deliver_radius_m=5_000,
            buyer_accept_radius_m=5_000,
        )
        assert allowed
        assert metres is None
        assert "not set a location" in why

    def test_the_reason_is_written_for_a_person(self):
        """It turns up next to a refused bid, so it cannot be a code."""
        _, _, why = within_reach(
            seller=MG_ROAD,
            buyer=MYSORE,
            seller_deliver_radius_m=5_000,
            buyer_accept_radius_m=5_000,
        )
        assert why[0].isdigit(), why
        assert "_" not in why
