"""The two signals. This is the whole product in one comparison.

    days_of_cover = current_stock / avg_daily_usage
    days_of_life  = earliest_expiry - today

    days_of_cover < reorder_lead_time_days  -> SHORTAGE
    days_of_cover > days_of_life            -> SURPLUS

That second line is the product: you will throw this away before you can use
it. It must be explainable to a judge in five seconds.

`docs/00-SPEC.md` leaves four cases undefined. They are decided here, in one
place, and each is covered by a table-driven test:

1. **Both rules fire at once** (cover 2, lead 3, life 1 — short *and*
   spoiling). SURPLUS wins. You cannot sensibly buy more of something you are
   about to throw away; clear the doomed stock first. The losing signal is
   returned on the result so the brain can log it rather than lose it.
2. **Zero usage.** Cover is infinite, not a division error. An item you never
   use, that has an expiry, is surplus — correctly.
3. **No expiry date.** Life is infinite, so SURPLUS can never fire. Dead stock
   with no expiry is a real problem but not an urgent one, and listing it
   would clutter the market.
4. **Surplus quantity.** The spec never says how much to list.
   `stock - (avg_daily_usage * days_of_life)` — everything you cannot consume
   before it dies. Shortage quantity is the gap to covering the lead time.

All arithmetic is Decimal. Never float: this feeds prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

# Below this, a signal is noise — do not list 4 grams of paneer.
DEFAULT_MIN_QTY = Decimal("0.5")

_Q = Decimal("0.001")


class SignalKind(StrEnum):
    SHORTAGE = "SHORTAGE"
    SURPLUS = "SURPLUS"


@dataclass(frozen=True, slots=True)
class SignalInput:
    sku: str
    unit: str
    stock_qty: Decimal
    avg_daily_usage: Decimal
    reorder_lead_time_days: int
    earliest_expiry: date | None
    today: date


@dataclass(frozen=True, slots=True)
class SignalResult:
    """`kind is None` means no signal — the healthy case."""

    sku: str
    unit: str
    kind: SignalKind | None
    qty: Decimal
    days_of_cover: Decimal | None  # None == infinite (no usage)
    days_of_life: Decimal | None  # None == infinite (no expiry)
    suppressed: SignalKind | None = None
    reason: str = ""


def days_of_cover(stock_qty: Decimal, avg_daily_usage: Decimal) -> Decimal | None:
    """How many days the stock lasts at the current rate.

    Returns None for "infinite" when nothing is being used. Never raises —
    a division error in the brain would take down the whole tick.
    """
    if avg_daily_usage <= 0:
        return None
    return (stock_qty / avg_daily_usage).quantize(_Q, rounding=ROUND_HALF_UP)


def days_of_life(earliest_expiry: date | None, today: date) -> Decimal | None:
    """Days until the earliest lot expires. None means no expiry is tracked.

    Stays negative for already-expired stock rather than clamping to zero, so
    the caller can tell "dies today" from "died on Tuesday".
    """
    if earliest_expiry is None:
        return None
    return Decimal((earliest_expiry - today).days)


def _round(qty: Decimal) -> Decimal:
    return qty.quantize(_Q, rounding=ROUND_HALF_UP)


def evaluate(inp: SignalInput, *, min_qty: Decimal = DEFAULT_MIN_QTY) -> SignalResult:
    """Decide whether this item is short, spare, or fine.

    Deterministic and side-effect free. Same inputs always give the same
    answer — the exchange downstream depends on that.
    """
    cover = days_of_cover(inp.stock_qty, inp.avg_daily_usage)
    life = days_of_life(inp.earliest_expiry, inp.today)

    lead = Decimal(inp.reorder_lead_time_days)

    # Infinite cover is never short. Boundaries are exclusive: cover == lead
    # is covered, cover == life lasts exactly as long as it lives.
    is_short = cover is not None and cover < lead
    is_spare = life is not None and (cover is None or cover > life)

    def result(
        kind: SignalKind | None,
        qty: Decimal,
        suppressed: SignalKind | None = None,
        reason: str = "",
    ) -> SignalResult:
        return SignalResult(
            sku=inp.sku,
            unit=inp.unit,
            kind=kind,
            qty=_round(qty),
            days_of_cover=cover,
            days_of_life=life,
            suppressed=suppressed,
            reason=reason,
        )

    if is_spare:
        # Everything that cannot be consumed before the earliest lot dies.
        # Negative life (already expired) means none of it is usable.
        usable_days = life if life is not None and life > 0 else Decimal(0)
        surplus = inp.stock_qty - (inp.avg_daily_usage * usable_days)
        if surplus < min_qty:
            return result(None, Decimal(0), reason="surplus below min_qty")

        if is_short:
            # Both fired. SURPLUS wins — see the module docstring. The losing
            # signal is reported so the brain can log it, not lose it.
            return result(
                SignalKind.SURPLUS,
                surplus,
                suppressed=SignalKind.SHORTAGE,
                reason=(
                    "SHORTAGE suppressed: stock spoils before the reorder lead "
                    "time, so clearing it beats buying more"
                ),
            )
        return result(SignalKind.SURPLUS, surplus)

    if is_short:
        # Enough to cover the reorder lead time.
        shortage = (inp.avg_daily_usage * lead) - inp.stock_qty
        if shortage < min_qty:
            return result(None, Decimal(0), reason="shortage below min_qty")
        return result(SignalKind.SHORTAGE, shortage)

    return result(None, Decimal(0), reason="healthy")
