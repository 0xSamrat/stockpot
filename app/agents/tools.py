"""The three questions an agent may ask, and the answers Python computes.

⚠️ THE TOOLS TAKE NO NUMBERS FROM THE MODEL.

The obvious shape is `check_timing(qty, daily_usage, days_of_life)` — the model
reads the figures out of the prompt and passes them in. Do not do that. It
reintroduces the bug fixed on 1 Aug: given the chance to transcribe 9.8 and 5,
a model will eventually transcribe 9.8 and 8, and be confidently wrong.

Instead every tool closes over the `AgentContext`. The model chooses WHICH
question to ask; Python supplies EVERY number and computes EVERY answer. That
is the split `docs/01-ARCHITECTURE.md` asks for: "LLM is used ONLY in
`deliberate`. All arithmetic in Python."

⚠️ THE THRESHOLDS ARE THE RULES' OWN.

Each check mirrors `app/agents/rules.py` exactly, so a tool answer and a rules
answer can never disagree. Two of them are the mistakes that made the model bid
once where the rules bid five times:

  - `check_supply` uses `stock - qty`, NOT minus committed
  - it compares against `my_sell_floor_days`, which is
    `reorder_lead_time × the kitchen's personality multiple` (0.8 to 1.3),
    not a flat lead time

Answers are plain English, not JSON. The model reads them; a human reads them
in the trace.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.agents.deliberate import AgentContext


def _r(value: Decimal | None) -> str:
    """One decimal. A model handed 1.9599999999 reads it as noise."""
    if value is None:
        return "unknown"
    return str(Decimal(value).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _money(minor: int | None, currency: str) -> str:
    if minor is None:
        return "unknown"
    symbol = {"INR": "₹", "USD": "$", "GBP": "£", "EUR": "€"}.get(currency, "")
    return f"{symbol}{minor / 100:,.2f}"


# ==========================================================================
# The three checks. Pure functions of context — no model input at all.
# ==========================================================================


def check_timing(ctx: AgentContext) -> str:
    """Can this kitchen get through the lot before it spoils?"""
    if ctx.my_avg_daily_usage <= 0:
        return (
            f"We do not currently cook with {ctx.item_name}, so we would not "
            "get through any of it."
        )
    days_to_use = ctx.qty / ctx.my_avg_daily_usage
    life = ctx.listing_days_of_life

    if life is None:
        return (
            f"At {ctx.my_avg_daily_usage}{ctx.unit} a day, {ctx.qty}{ctx.unit} "
            f"would last us {_r(days_to_use)} days. How long this lot has left "
            "is not known."
        )
    verdict = (
        "We WOULD get through it in time."
        if days_to_use <= life
        else "We would NOT get through it before it turns."
    )
    return (
        f"At {ctx.my_avg_daily_usage}{ctx.unit} a day, {ctx.qty}{ctx.unit} "
        f"would last us {_r(days_to_use)} days. This lot has {_r(life)} days "
        f"of life left. {verdict}"
    )


def check_price(ctx: AgentContext) -> str:
    """Is the calculated price good value — FROM OUR SIDE of the trade?

    ⚠️ THE SAME NUMBER MEANS OPPOSITE THINGS EITHER WAY ROUND. Below the
    reference is a bargain when buying and selling yourself short when
    selling. Found live: a seller refused a perfectly good sale because this
    told it "below the reference — good value", which it correctly read as a
    reason not to sell.
    """
    proposed, reference = ctx.proposed_bid_minor, ctx.reference_price_minor
    if proposed is None:
        return "No price has been calculated for this lot, so we cannot trade."
    if reference is None:
        return (
            f"The calculated price is {_money(proposed, ctx.currency)}. There "
            "is no reference price to compare it against."
        )

    buying = ctx.kind == "SURPLUS"
    gap = abs(reference - proposed) / reference * 100
    below = proposed < reference

    if buying:
        verdict = (
            f"We would pay {gap:.0f}% BELOW the going rate — good value for us."
            if below
            else f"We would pay {gap:.0f}% above the going rate — not a bargain."
        )
    else:
        verdict = (
            f"We would be paid {gap:.0f}% below the going rate — a little "
            "under, but this is surplus we would otherwise waste."
            if below
            else f"We would be paid {gap:.0f}% ABOVE the going rate — a good "
            "price for us."
        )

    return (
        f"The calculated price is {_money(proposed, ctx.currency)} against a "
        f"market reference of {_money(reference, ctx.currency)}. {verdict}"
    )


def check_supply(ctx: AgentContext) -> str:
    """Would selling this leave the kitchen short before a delivery arrives?"""
    if ctx.kind != "SHORTAGE":
        return "We would be buying here, not selling, so our own supply is not at risk."
    if ctx.my_stock_qty < ctx.qty:
        return (
            f"We only hold {ctx.my_stock_qty}{ctx.unit} and they want "
            f"{ctx.qty}{ctx.unit}. We cannot supply this."
        )

    # ⚠️ stock - qty, NOT minus committed. `_decide_shortage` does it this way.
    spare = ctx.my_stock_qty - ctx.qty
    if ctx.my_avg_daily_usage <= 0:
        return (
            f"After selling we would still hold {_r(spare)}{ctx.unit}, and we "
            "do not currently cook with it, so we would not run short."
        )

    cover_after = spare / ctx.my_avg_daily_usage
    floor = (
        ctx.my_sell_floor_days
        if ctx.my_sell_floor_days is not None
        else ctx.my_reorder_lead_time_days
    )
    verdict = (
        "That is comfortably above our own floor — this sale is within policy."
        if cover_after >= floor
        else "That would take us BELOW our own floor before a replacement arrives."
    )
    return (
        f"After selling {ctx.qty}{ctx.unit} we would hold {_r(spare)}"
        f"{ctx.unit}, which is {_r(cover_after)} days of cover. This kitchen "
        f"will not sell below {_r(floor)} days. {verdict}"
    )


# What the model is offered, and what each one is for.
TOOLS: dict[str, tuple[str, object]] = {
    "check_timing": (
        "Whether this kitchen can get through the lot before it spoils. "
        "Ask this when buying.",
        check_timing,
    ),
    "check_price": (
        "Whether the already-calculated price is good value against the "
        "market reference.",
        check_price,
    ),
    "check_supply": (
        "Whether selling would leave this kitchen short before a replacement "
        "arrives. Ask this when selling.",
        check_supply,
    ),
}


def run_tool(name: str, ctx: AgentContext) -> str:
    """Answer one question. An unknown name is answered, not raised — a model
    inventing a tool must not crash a market round."""
    entry = TOOLS.get(name)
    if entry is None:
        return (
            f"There is no check called {name!r}. The ones available are: "
            f"{', '.join(TOOLS)}."
        )
    return entry[1](ctx)  # type: ignore[operator]
