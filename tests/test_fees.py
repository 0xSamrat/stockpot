"""The platform fee — table driven, because it is money arithmetic.

The rules being pinned down here:

  1. the fee comes off the SELLER, never added onto the buyer
  2. rounding always favours the seller
  3. it is integer arithmetic, so nothing drifts by fractions of a paisa
  4. the two sides always add back up to exactly what the buyer paid
"""

from __future__ import annotations

import pytest

from app.settlement.fees import split_charge


class TestTheArithmetic:
    @pytest.mark.parametrize(
        ("gross", "bps", "fee", "net"),
        [
            # ₹1,000.00 at 2.8% is ₹28.00 exactly.
            (100_000, 280, 2_800, 97_200),
            # The real figure from the handover run: ₹3,554.03.
            (355_403, 280, 9_951, 345_452),
            # Nothing owed, nothing taken.
            (0, 280, 0, 0),
            # A fee of zero must produce no fee at all, not a zero-value row.
            (100_000, 0, 0, 100_000),
            # 100% is arithmetically valid even if commercially absurd.
            (100_000, 10_000, 100_000, 0),
            # One paisa cannot be split, so the seller keeps it.
            (1, 280, 0, 1),
        ],
    )
    def test_the_split_is_exact(self, gross: int, bps: int, fee: int, net: int) -> None:
        s = split_charge(gross, fee_bps=bps)
        assert s.fee_minor == fee
        assert s.net_minor == net

    @pytest.mark.parametrize("gross", [1, 7, 99, 100, 12_345, 355_403, 999_999])
    def test_the_two_sides_always_add_back_up(self, gross: int) -> None:
        """No paisa is ever created or lost in the split."""
        s = split_charge(gross, fee_bps=280)
        assert s.fee_minor + s.net_minor == gross == s.gross_minor

    @pytest.mark.parametrize("gross", [1, 7, 99, 3_571, 355_403])
    def test_rounding_always_favours_the_seller(self, gross: int) -> None:
        """Never round the fee up. The seller did not set this rule."""
        exact_fee = gross * 280 / 10_000
        assert split_charge(gross, fee_bps=280).fee_minor <= exact_fee

    def test_the_buyer_never_pays_more_because_of_the_fee(self) -> None:
        """`gross` is the winning price, untouched.

        If the fee were added on top, the buyer's mandate cap would no longer
        bound what they actually pay — and the one line in docs/00-SPEC.md
        about the card network enforcing the ceiling would become false.
        """
        assert split_charge(100_000, fee_bps=280).gross_minor == 100_000


class TestItRefusesNonsense:
    def test_a_negative_charge_is_refused(self) -> None:
        with pytest.raises(ValueError, match="cannot be negative"):
            split_charge(-1, fee_bps=280)

    @pytest.mark.parametrize("bps", [-1, 10_001])
    def test_an_impossible_fee_is_refused(self, bps: int) -> None:
        """Over 100% would pay the seller a negative amount; under 0% would pay
        them more than the buyer paid."""
        with pytest.raises(ValueError, match="basis points"):
            split_charge(100_000, fee_bps=bps)


class TestHowItReads:
    @pytest.mark.parametrize(
        ("bps", "shown"),
        [(280, "2.8%"), (250, "2.5%"), (300, "3%"), (0, "0%"), (1_000, "10%")],
    )
    def test_the_percentage_reads_cleanly_on_screen(self, bps: int, shown: str) -> None:
        """No "2.80%" and no "3.0%" — a kitchen owner reads this."""
        assert split_charge(100_000, fee_bps=bps).fee_percent == shown


def test_the_default_comes_from_config() -> None:
    """2.8% unless someone changes it, and it comes from one place."""
    from app.config import get_settings

    assert split_charge(100_000).fee_bps == get_settings().platform_fee_bps
