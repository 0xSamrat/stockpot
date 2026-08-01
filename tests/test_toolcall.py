"""P5-02 (tools) — the agent that asks before it answers.

The tests that carry weight:

  1. the tools take NO numbers from the model — it cannot get a sum wrong
  2. a tool answer and a rules answer can never disagree
  3. a model that keeps asking questions is stopped, and never hangs a market
"""

from __future__ import annotations

from decimal import Decimal

from app.agents.deliberate import Act, AgentContext
from app.agents.rules import RuleDeliberator
from app.agents.toolcall import ToolCallingDeliberator, _tool_schema
from app.agents.tools import TOOLS, check_price, check_supply, check_timing, run_tool
from app.clients.openai import FakeToolCallingClient

ANSWER_YES = {
    "bid": True,
    "reasoning": "Good price and we can use it.",
    "confidence": 0.8,
}
ANSWER_NO = {
    "bid": False,
    "reasoning": "We could not get through it.",
    "confidence": 0.9,
}


def ctx(**over) -> AgentContext:
    base = dict(
        restaurant_id="r-1",
        restaurant_name="Cafe Alpha",
        listing_id="l-1",
        kind="SURPLUS",
        item_sku="paneer",
        item_name="Paneer",
        qty=Decimal("9.8"),
        unit="kg",
        my_stock_qty=Decimal("40"),
        my_days_of_cover=Decimal("8"),
        my_avg_daily_usage=Decimal("5"),
        my_committed_qty=Decimal("6"),
        my_reorder_lead_time_days=Decimal("3"),
        my_sell_floor_days=Decimal("2.4"),
        listing_days_of_life=Decimal("4"),
        proposed_bid_minor=267_344,
        reference_price_minor=313_600,
        currency="INR",
    )
    base.update(over)
    return AgentContext(**base)


# ==========================================================================
# THE point: the model never touches a number
# ==========================================================================


def test_no_tool_accepts_any_parameters():
    """THE design decision. `check_timing(qty, usage, days)` would let the
    model transcribe 9.8 and 5, and eventually transcribe 9.8 and 8. Every
    tool takes its figures from the context instead."""
    for spec in _tool_schema():
        params = spec["function"]["parameters"]
        assert params["properties"] == {}, spec["function"]["name"]
        assert params["required"] == []


def test_the_tools_answer_from_the_context():
    answer = check_timing(ctx())
    # 9.8kg at 5kg/day = 2 days, against 4 days of life.
    assert "2.0 days" in answer
    assert "4.0 days of life" in answer
    assert "WOULD get through it in time" in answer


def test_an_invented_tool_is_answered_not_raised():
    """A model that hallucinates a tool must not crash a market round."""
    answer = run_tool("check_the_vibes", ctx())
    assert "no check called" in answer
    assert "check_timing" in answer


# ==========================================================================
# The tools must not drift from the rules
# ==========================================================================


def test_check_supply_uses_stock_minus_qty_not_minus_committed():
    """One of the two bugs that made the model bid once where the rules bid
    five times. `_decide_shortage` keeps `stock - qty`."""
    answer = check_supply(ctx(kind="SHORTAGE"))
    # 40 - 9.8 = 30.2, NOT 40 - 6 - 9.8 = 24.2
    assert "30.2kg" in answer
    assert "24.2" not in answer


def test_check_supply_uses_the_kitchens_own_floor():
    """The other bug. The floor is lead_time × personality multiple (0.8-1.3),
    not a flat lead time — a bold kitchen runs thinner than a cautious one."""
    answer = check_supply(ctx(kind="SHORTAGE", my_sell_floor_days=Decimal("2.4")))
    assert "will not sell below 2.4 days" in answer
    assert "within policy" in answer


def test_check_supply_refuses_when_it_would_leave_us_short():
    answer = check_supply(
        ctx(
            kind="SHORTAGE",
            my_stock_qty=Decimal("12"),
            my_avg_daily_usage=Decimal("6"),
            my_sell_floor_days=Decimal("3"),
        )
    )
    assert "BELOW our own floor" in answer


def test_check_supply_says_so_when_we_are_buying():
    assert "not at risk" in check_supply(ctx(kind="SURPLUS"))


def test_check_price_reads_the_same_number_differently_on_each_side():
    """FOUND LIVE. Below the reference is a bargain when buying and selling
    yourself short when selling. A seller refused a perfectly good sale
    because this said "good value", which it correctly read as a reason not
    to sell."""
    buying = check_price(ctx(kind="SURPLUS"))
    selling = check_price(ctx(kind="SHORTAGE"))

    assert "₹2,673.44" in buying
    assert "good value for us" in buying
    assert "We would pay" in buying

    assert "We would be paid" in selling
    assert "good value for us" not in selling
    # Selling below the reference is framed as the trade it is, not a warning.
    assert "otherwise waste" in selling


def test_check_price_says_when_a_seller_is_getting_a_good_price():
    answer = check_price(
        ctx(kind="SHORTAGE", proposed_bid_minor=400_000, reference_price_minor=313_600)
    )
    assert "ABOVE the going rate" in answer
    assert "good price for us" in answer


def test_check_timing_handles_an_item_we_do_not_cook_with():
    answer = check_timing(ctx(my_avg_daily_usage=Decimal(0)))
    assert "do not currently cook with" in answer


# ==========================================================================
# The conversation
# ==========================================================================


async def test_it_asks_checks_then_decides():
    client = FakeToolCallingClient([["check_timing", "check_price"], ANSWER_YES])
    d = ToolCallingDeliberator(client)

    decision = await d.decide(ctx())

    assert decision.act is Act.BID
    assert "tools" in decision.tags
    assert "tool:check_timing" in decision.tags
    assert "tool:check_price" in decision.tags


async def test_the_tool_answers_reach_the_model():
    """Otherwise the checks are theatre."""
    client = FakeToolCallingClient([["check_timing"], ANSWER_YES])
    await ToolCallingDeliberator(client).decide(ctx())

    final_turn = client.turns[-1]
    tool_messages = [m for m in final_turn if m.get("role") == "tool"]
    assert tool_messages
    assert "WOULD get through it in time" in tool_messages[0]["content"]


async def test_it_can_answer_without_asking_anything():
    """A model that is already sure is not a failure."""
    client = FakeToolCallingClient([ANSWER_NO])
    decision = await ToolCallingDeliberator(client).decide(ctx())

    assert decision.act is Act.ABSTAIN
    assert "tools" in decision.tags


async def test_a_yes_with_no_computed_price_is_still_not_a_bid():
    client = FakeToolCallingClient([ANSWER_YES])
    decision = await ToolCallingDeliberator(client).decide(ctx(proposed_bid_minor=None))
    assert decision.act is Act.ABSTAIN


# ==========================================================================
# It must never hang a market
# ==========================================================================


async def test_a_model_that_never_stops_asking_falls_back():
    """THE one. Left alone, a model can ask questions forever."""
    client = FakeToolCallingClient(
        [["check_timing"], ["check_price"], ["check_supply"], ["check_timing"]]
    )
    decision = await ToolCallingDeliberator(client).decide(ctx())

    assert "llm_unavailable" in decision.tags
    assert decision.model is None, "the audit row must not credit a model"
    assert decision.reasoning, "the rules still produced a reason"


async def test_the_tools_are_taken_away_on_the_last_round():
    """The only reliable way to make a model answer."""
    client = FakeToolCallingClient([["check_timing"], ["check_price"], ANSWER_YES])
    await ToolCallingDeliberator(client).decide(ctx())

    assert client.forced == [False, False, True]


async def test_a_broken_client_falls_back_to_rules():
    class Broken:
        model = "broken"

        async def chat(self, **_):
            raise RuntimeError("openai is down")

    decision = await ToolCallingDeliberator(Broken()).decide(ctx())

    assert "llm_unavailable" in decision.tags
    assert decision.model is None


async def test_a_reply_with_neither_answer_nor_tools_falls_back():
    class Empty:
        model = "empty"

        async def chat(self, **_):
            return {"content": None, "tool_calls": None}

    decision = await ToolCallingDeliberator(Empty()).decide(ctx())
    assert "llm_unavailable" in decision.tags


async def test_unparseable_json_falls_back():
    class Garbage:
        model = "garbage"

        async def chat(self, **_):
            return {"content": "I think you should buy it!", "tool_calls": None}

    decision = await ToolCallingDeliberator(Garbage()).decide(ctx())
    assert "llm_unavailable" in decision.tags


# ==========================================================================
# Agreement with the rules — the bar the single-call version had to clear
# ==========================================================================


async def test_the_checks_agree_with_the_rules_on_the_same_facts():
    """If a tool said "fits" where the rules said "does not", the two halves
    of the system would be telling a judge different things."""
    rules = RuleDeliberator()

    cases = [
        ctx(),  # buy, fits, cheap
        ctx(listing_days_of_life=Decimal("1"), my_avg_daily_usage=Decimal("1")),
        ctx(kind="SHORTAGE", my_stock_qty=Decimal("60")),
        ctx(
            kind="SHORTAGE",
            my_stock_qty=Decimal("12"),
            my_avg_daily_usage=Decimal("6"),
            my_sell_floor_days=Decimal("3"),
        ),
    ]
    for c in cases:
        rule_decision = await rules.decide(c)
        if c.kind == "SHORTAGE":
            tool_answer = check_supply(c)
            positive = "within policy" in tool_answer
        else:
            tool_answer = check_timing(c)
            positive = "WOULD get through" in tool_answer
        assert positive == (rule_decision.act is Act.BID), (
            f"{c.kind}: tool said {positive}, rules said {rule_decision.act}\n"
            f"{tool_answer}"
        )


def test_every_tool_is_offered_to_the_model():
    names = {s["function"]["name"] for s in _tool_schema()}
    assert names == set(TOOLS)
