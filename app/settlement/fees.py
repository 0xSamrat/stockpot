"""What Stockpot keeps from a trade.

One function, and it is deliberately tiny, because it decides how much money a
real restaurant receives.

⚠️ INTEGER ARITHMETIC ONLY. Money is minor units (paise) everywhere behind
this line, and 2.8% cannot be written exactly in binary floating point. Doing
this in floats would produce a fee that is a fraction of a paisa out, and that
error would compound across every trade in the ledger.

⚠️ ROUNDING FAVOURS THE SELLER. `//` floors, so a fee of 27.99 paise is
charged as 27. The seller did not set this rule, so the rounding goes their
way — the same principle as P6-04, where a partial delivery rounds in the
buyer's favour because the seller set the price.
"""

from __future__ import annotations

from typing import NamedTuple

from app.config import get_settings


class Split(NamedTuple):
    """How one charge divides up.

    `gross` is what the buyer paid — the price that won the auction. It is
    never increased by the fee: a fee added on top would mean the buyer's
    mandate cap no longer bounds what they actually pay, which would break the
    one claim in `docs/00-SPEC.md` that the card network enforces the ceiling.
    """

    gross_minor: int
    fee_minor: int
    net_minor: int
    fee_bps: int

    @property
    def fee_percent(self) -> str:
        """For screens. `280` -> `"2.8%"`, `250` -> `"2.5%"`, `300` -> `"3%"`."""
        return f"{self.fee_bps / 100:g}%"


def split_charge(gross_minor: int, *, fee_bps: int | None = None) -> Split:
    """Divide a charge into the seller's share and Stockpot's cut.

    >>> split_charge(100_000, fee_bps=280)          # ₹1,000.00 at 2.8%
    Split(gross_minor=100000, fee_minor=2800, net_minor=97200, fee_bps=280)

    Zero fee is legitimate and must produce no fee row at all:

    >>> split_charge(100_000, fee_bps=0).fee_minor
    0
    """
    if gross_minor < 0:
        raise ValueError(f"a charge cannot be negative: {gross_minor}")

    bps = get_settings().platform_fee_bps if fee_bps is None else fee_bps
    if not 0 <= bps <= 10_000:
        raise ValueError(f"fee_bps must be 0–10000 basis points, got {bps}")

    # Floor division, so any fraction of a paisa stays with the seller.
    fee = gross_minor * bps // 10_000
    return Split(
        gross_minor=gross_minor,
        fee_minor=fee,
        net_minor=gross_minor - fee,
        fee_bps=bps,
    )
