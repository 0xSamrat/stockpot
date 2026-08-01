"""Split a big spoiling lot into parcels several kitchens can each absorb.

THE PROBLEM THIS SOLVES, found by running the whole chain on 31 Jul:

A surplus is by definition more than the seller can use — so a single buyer
usually cannot absorb it either. A buyer can only take
`their_daily_usage × days_of_life`; everything above that is worthless to them
at ANY price. A 28kg lot with one day left drew ZERO bids, and every agent was
right to refuse it.

Splitting it into four 7kg parcels makes the lot fungible: four kitchens each
take a share, and food that would have been binned gets eaten.

Pure arithmetic. No database, no clock, no model. Deterministic, because the
same lot must split the same way every time or the demo is not reproducible.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

# Below this a parcel is not worth the drive. Better one lot that may not clear
# than six trades nobody will bother making.
MIN_PARCEL_QTY = Decimal("2")

# Six kitchens in the cluster. More parcels than possible buyers just thins
# every auction and fills the screen with dead listings.
MAX_PARCELS = 6

# Parcels are sized a little UNDER a buyer's theoretical capacity. Nobody plans
# to use the very last gram on the last day, and a parcel sized to exactly
# `usage x days_of_life` leaves a buyer no margin at all — so every cautious
# kitchen refuses it and the lot goes to whoever is least careful.
PARCEL_SAFETY = Decimal("0.85")

_Q = Decimal("0.001")


@dataclass(frozen=True, slots=True)
class ParcelPlan:
    """How one lot should be broken up.

    `quantities` + `unsellable` always equals `total`. The split half is what
    the market can absorb; the rest genuinely has no buyer at any price, and
    saying so is more useful than listing food nobody can eat.
    """

    total: Decimal
    quantities: tuple[Decimal, ...]
    buyer_capacity: Decimal | None
    reason: str
    unsellable: Decimal = Decimal(0)

    @property
    def count(self) -> int:
        return len(self.quantities)

    @property
    def split(self) -> bool:
        return self.count > 1

    @property
    def listed_qty(self) -> Decimal:
        return sum(self.quantities, Decimal(0))


def buyer_capacity(
    typical_daily_usage: Decimal, days_of_life: Decimal | int | None
) -> Decimal | None:
    """The most one kitchen can realistically get through before it spoils.

    `None` means unbounded — nothing is spoiling, so there is no ceiling.
    """
    if days_of_life is None:
        return None
    days = Decimal(days_of_life)
    if days <= 0 or typical_daily_usage <= 0:
        return None
    return (typical_daily_usage * days * PARCEL_SAFETY).quantize(_Q)


def plan_parcels(
    total: Decimal,
    *,
    typical_daily_usage: Decimal,
    days_of_life: Decimal | int | None,
    min_parcel: Decimal = MIN_PARCEL_QTY,
    max_parcels: int = MAX_PARCELS,
) -> ParcelPlan:
    """Decide how to break a lot up.

    Guarantees, all covered by tests:
      - `quantities` + `unsellable` sums EXACTLY to `total` — no food invented
        or lost
      - NO PARCEL EXCEEDS what one kitchen can eat in time. An earlier version
        capped the parcel COUNT instead, which produced 10kg parcels for a 6kg
        appetite and drew zero bids — the exact problem parcels exist to solve.
      - at most `max_parcels` parcels, because there are only so many kitchens
      - anything beyond `capacity × max_parcels` is reported as UNSELLABLE
        rather than listed. The market cannot absorb it, and pretending
        otherwise fills the screen with auctions that will never clear.
    """
    total = Decimal(total)
    if total <= 0:
        return ParcelPlan(total, (), None, "nothing to list")

    capacity = buyer_capacity(typical_daily_usage, days_of_life)

    if capacity is None:
        return ParcelPlan(
            total, (total,), None, "nothing is spoiling — no need to split"
        )

    if total <= capacity:
        return ParcelPlan(
            total, (total,), capacity, "one buyer can absorb the whole lot"
        )

    if capacity < min_parcel:
        return ParcelPlan(
            total,
            (total,),
            capacity,
            f"a buyer could only take {capacity}, below the {min_parcel} minimum",
        )

    wanted = math.ceil(total / capacity)
    count = min(wanted, max_parcels)

    absorbable = (capacity * count).quantize(_Q)
    if total <= absorbable:
        # The whole lot fits. Spread it evenly so no parcel exceeds capacity.
        listed, unsellable = total, Decimal(0)
        base = (listed / count).quantize(_Q, rounding=ROUND_DOWN)
        quantities = [base] * (count - 1)
        quantities.append((listed - base * (count - 1)).quantize(_Q))
        reason = f"split into {count} so each buyer can use its share in time"
    else:
        # More than this market can eat. List what it can; be honest about
        # the rest instead of posting auctions that will never clear.
        listed = absorbable
        unsellable = (total - absorbable).quantize(_Q)
        quantities = [capacity] * count
        reason = (
            f"market can absorb {listed} across {count} buyers; "
            f"{unsellable} has no buyer in time"
        )

    return ParcelPlan(total, tuple(quantities), capacity, reason, unsellable)
