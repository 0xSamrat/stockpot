"""`RuleDeliberator` — a stand-in decision-maker for TESTING.

Its job is to prove the pipeline works end to end without waiting on a model:
signal → listing → six agents deliberate → bids → winner → delivery → charge.
When an OpenAI key lands, `OpenAIDeliberator` replaces this behind the same
interface and nothing else changes.

⚠️ THIS IS A TEST DOUBLE, NOT AN AI. If a demo is ever recorded with this
active, the narration and the write-up must say so plainly. Calling a rules
engine "our AI agent" is the kind of claim that unravels under one follow-up
question.

The reasoning strings are written to be varied and specific, because they are
the thing that makes the pipeline testable: if six agents produce six identical
sentences, a broken reasoning panel looks fine and nobody notices.

PERSONALITIES exist for the same reason. Six agents that always agree hide
whichever bug makes them all behave identically.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import structlog

from app.agents.deliberate import Act, AgentContext, Decision

log = structlog.get_logger("app.agents.rules")


@dataclass(frozen=True, slots=True)
class Personality:
    """How one restaurant behaves. Data, not code — the same rules run for all
    six, so any difference on screen comes from these numbers alone."""

    key: str
    label: str
    # 0..1. Only moves a bid WITHIN the legal range (see pricing.py).
    eagerness: Decimal
    # Buy when cover falls below this many days.
    restock_below_days: Decimal
    # How much cover to keep back when SELLING, as a multiple of the reorder
    # lead time. Separate from `restock_below_days` on purpose: a kitchen will
    # sell down past its reorder point, because it will simply reorder. What it
    # will NOT do is sell down to where it runs out before the delivery lands.
    #
    # Using one number for both decisions meant kitchens holding five days of
    # stock refused every sale, and the demo showed one bidder instead of four.
    sell_floor_multiple: Decimal
    # How much of the remaining shelf life this kitchen is willing to need in
    # order to get through a lot. 0.8 = "I want to finish with a fifth of the
    # time to spare"; 1.3 = "I will take a chance".
    #
    # This REPLACED a blunt `min_days_of_life` threshold, which refused
    # anything short-dated no matter how small the parcel. Once lots are split
    # to fit a buyer, the honest question is not "how long has it got?" but
    # "can I finish MY share in time?".
    time_tolerance: Decimal
    # Refuse to hold more than this many days of cover.
    max_days_of_cover: Decimal


PERSONALITIES: dict[str, Personality] = {
    "cautious": Personality(
        key="cautious",
        label="buys late, holds little",
        eagerness=Decimal("0.25"),
        restock_below_days=Decimal("2"),
        sell_floor_multiple=Decimal("1.3"),
        time_tolerance=Decimal("0.8"),
        max_days_of_cover=Decimal("5"),
    ),
    "balanced": Personality(
        key="balanced",
        label="steady",
        eagerness=Decimal("0.5"),
        restock_below_days=Decimal("3"),
        sell_floor_multiple=Decimal("1.0"),
        time_tolerance=Decimal("1.0"),
        max_days_of_cover=Decimal("8"),
    ),
    "aggressive": Personality(
        key="aggressive",
        label="stocks up on a bargain",
        eagerness=Decimal("0.85"),
        restock_below_days=Decimal("5"),
        sell_floor_multiple=Decimal("0.8"),
        time_tolerance=Decimal("1.3"),
        max_days_of_cover=Decimal("14"),
    ),
    "bulk": Personality(
        key="bulk",
        label="high volume, low margin",
        eagerness=Decimal("0.7"),
        restock_below_days=Decimal("4"),
        sell_floor_multiple=Decimal("0.9"),
        time_tolerance=Decimal("1.1"),
        max_days_of_cover=Decimal("12"),
    ),
}
DEFAULT_PERSONALITY = PERSONALITIES["balanced"]


def personality_for(restaurant_id: str) -> Personality:
    """Stable assignment from the restaurant id.

    Deterministic on purpose — the same restaurant must behave the same way on
    every run, or the demo is not reproducible.
    """
    keys = sorted(PERSONALITIES)
    idx = sum(ord(c) for c in str(restaurant_id)) % len(keys)
    return PERSONALITIES[keys[idx]]


def _fmt_money(minor: int | None, currency: str) -> str:
    if minor is None:
        return "an unknown amount"
    symbol = "₹" if currency == "INR" else ""
    return f"{symbol}{minor / 100:,.2f}"


def _fmt_days(days: Decimal | None) -> str:
    if days is None:
        return "no expiry tracked"
    d = Decimal(days)
    if d <= 0:
        return "already past its date"
    if d == 1:
        return "1 day left"
    return f"{d.normalize()} days left"


class RuleDeliberator:
    """Deterministic stand-in. Same interface as the real thing."""

    def __init__(self, personality: Personality | None = None) -> None:
        self._personality = personality

    @property
    def name(self) -> str:
        return "rules"

    def personality(self, ctx: AgentContext) -> Personality:
        return self._personality or personality_for(ctx.restaurant_id)

    async def decide(self, ctx: AgentContext) -> Decision:
        p = self.personality(ctx)
        decision = (
            self._decide_surplus(ctx, p)
            if ctx.kind == "SURPLUS"
            else self._decide_shortage(ctx, p)
        )
        log.info(
            "agent.deliberated",
            restaurant=ctx.restaurant_name,
            listing_id=ctx.listing_id,
            item=ctx.item_sku,
            act=str(decision.act),
            personality=p.key,
        )
        return decision

    # ------------------------------------------------------------------
    # Someone is selling. Should I buy?
    # ------------------------------------------------------------------

    def _decide_surplus(self, ctx: AgentContext, p: Personality) -> Decision:
        life = ctx.listing_days_of_life
        cover = ctx.my_days_of_cover
        price = _fmt_money(ctx.proposed_bid_minor, ctx.currency)
        ref = _fmt_money(ctx.reference_price_minor, ctx.currency)

        if ctx.proposed_bid_minor is None:
            return Decision(
                Act.ABSTAIN,
                f"I have no reference price for {ctx.item_name}, so I cannot "
                "tell whether this is a good deal. Sitting this one out.",
                confidence=0.9,
                tags=("no_price",),
            )

        if ctx.my_avg_daily_usage <= 0:
            return Decision(
                Act.ABSTAIN,
                f"We do not cook with {ctx.item_name} at the moment. Cheap is "
                "not the same as useful.",
                confidence=0.95,
                tags=("unused_item",),
            )

        # THE interesting one: it is a bargain, and I still cannot finish it.
        # Note this asks about THIS parcel, not about the shelf life in the
        # abstract — a 6kg share of a 60kg lot is a completely different
        # proposition from the whole lot.
        # Everything short-dated I would be holding: this parcel PLUS whatever
        # I have already committed to elsewhere. Without the second half, a
        # kitchen bids on parcel 1, wins it, then judges parcel 2 as though its
        # hands were empty — and sweeps the whole lot while five neighbours get
        # nothing.
        to_consume = ctx.qty + ctx.my_committed_qty
        days_i_need = (
            (to_consume / ctx.my_avg_daily_usage)
            if ctx.my_avg_daily_usage > 0
            else None
        )
        if (
            life is not None
            and days_i_need is not None
            and days_i_need > Decimal(life) * p.time_tolerance
        ):
            return Decision(
                Act.ABSTAIN,
                f"{ctx.item_name} at {price} is well under the {ref} reference, "
                f"but it has {_fmt_days(life)} and we would need about "
                f"{days_i_need.quantize(Decimal('0.1'))} days to get through "
                f"{to_consume}{ctx.unit}"
                + (
                    f" (including {ctx.my_committed_qty}{ctx.unit} already "
                    "committed elsewhere)"
                    if ctx.my_committed_qty > 0
                    else ""
                )
                + ". I would be buying someone else's waste.",
                confidence=0.85,
                tags=("spoils_too_soon", "bargain"),
            )

        if cover is not None and Decimal(cover) > p.max_days_of_cover:
            return Decision(
                Act.ABSTAIN,
                f"We already hold {Decimal(cover).quantize(Decimal('0.1'))} days "
                f"of {ctx.item_name}. Taking more at {price} would just move the "
                "spoilage problem into our fridge.",
                confidence=0.8,
                tags=("already_stocked",),
            )

        urgency = (
            f"it has {_fmt_days(life)}, so this price will not last"
            if life is not None and Decimal(life) <= 2
            else "the price is below our usual cost"
        )
        cover_txt = (
            f"we are down to {Decimal(cover).quantize(Decimal('0.1'))} days of cover"
            if cover is not None
            else "we use it steadily"
        )
        return Decision(
            Act.BID,
            f"{ctx.qty}{ctx.unit} of {ctx.item_name} at {price} against a {ref} "
            f"reference — {urgency}, and {cover_txt}. Worth bidding.",
            confidence=0.75,
            tags=("good_price", p.key),
        )

    # ------------------------------------------------------------------
    # Someone needs it. Should I sell?
    # ------------------------------------------------------------------

    def _decide_shortage(self, ctx: AgentContext, p: Personality) -> Decision:
        price = _fmt_money(ctx.proposed_bid_minor, ctx.currency)

        if ctx.proposed_bid_minor is None:
            return Decision(
                Act.ABSTAIN,
                f"No reference price for {ctx.item_name} — I will not quote blind.",
                confidence=0.9,
                tags=("no_price",),
            )

        if ctx.my_stock_qty < ctx.qty:
            return Decision(
                Act.ABSTAIN,
                f"They need {ctx.qty}{ctx.unit} of {ctx.item_name} and we only "
                f"hold {ctx.my_stock_qty}{ctx.unit}. I will not promise stock "
                "we do not have.",
                confidence=0.95,
                tags=("insufficient_stock",),
            )

        spare = ctx.my_stock_qty - ctx.qty
        my_cover_after = (
            (spare / ctx.my_avg_daily_usage) if ctx.my_avg_daily_usage > 0 else None
        )
        # Would this leave us short before a replacement arrives? That, not the
        # reorder point, is the real reason to refuse a sale.
        floor = ctx.my_reorder_lead_time_days * p.sell_floor_multiple
        if my_cover_after is not None and my_cover_after < floor:
            return Decision(
                Act.ABSTAIN,
                f"Selling {ctx.qty}{ctx.unit} of {ctx.item_name} would leave us "
                f"{my_cover_after.quantize(Decimal('0.1'))} days of cover, and a "
                f"replacement takes {ctx.my_reorder_lead_time_days} days. "
                "We would be the ones short.",
                confidence=0.85,
                tags=("would_leave_us_short",),
            )

        life_txt = (
            f" Ours has {_fmt_days(ctx.listing_days_of_life)}, so moving it now "
            "suits us too."
            if ctx.listing_days_of_life is not None
            and Decimal(ctx.listing_days_of_life) <= 3
            else ""
        )
        return Decision(
            Act.BID,
            f"We can spare {ctx.qty}{ctx.unit} of {ctx.item_name} and still keep "
            f"{spare}{ctx.unit} back. Quoting {price}.{life_txt}",
            confidence=0.8,
            tags=("can_supply", p.key),
        )
