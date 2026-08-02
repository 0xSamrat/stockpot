"""P5-05 — the full autonomous cycle.

`docs/03-PLAN.md`: "surplus detected → listed → 3 agents bid → winner declared,
with zero human input."

Runs on `RuleDeliberator`, the stand-in. When an OpenAI key lands the same
tests should pass against `OpenAIDeliberator` — that is the point of the seam.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.agents import Act, AgentContext, Deliberator, RuleDeliberator, personality_for
from app.agents.runner import consider_listing, group_for, run_market_round
from app.brain import store as brain_store
from app.brain.pricing import surplus_reserve_minor
from app.brain.recipes import default_recipe_book
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.models import AgentDecision, Bid, Item, Restaurant, StockSnapshot

D = Decimal
TODAY = date(2026, 8, 1)


@pytest.fixture
def book():
    return default_recipe_book()


@pytest.fixture
async def market(db_session, book):
    """Six restaurants, all stocking paneer, all cooking with it."""
    from app.clients.inventory import Order, OrderLine

    names = [
        "Judge's Cafe",
        "Cafe Alpha",
        "Cafe Bravo",
        "Cafe Charlie",
        "Cafe Delta",
        "Cafe Echo",
    ]
    restaurants, items = [], {}
    for name in names:
        r = Restaurant(name=name)
        db_session.add(r)
        await db_session.flush()
        restaurants.append(r)

        for sku in ("paneer", "butter", "tomato", "onion", "cream", "garlic"):
            it = Item(
                restaurant_id=r.id,
                sku=sku,
                name=sku.title(),
                unit=book.units[sku],
                shelf_life_days=book.shelf_life_days[sku],
                reorder_lead_time_days=3,
            )
            db_session.add(it)
            items[(r.id, sku)] = it
        await db_session.flush()

        # Two weeks of steady trade so every agent has real usage figures.
        orders = [
            Order(
                provider_order_id=f"{r.id}-pbm-{n}",
                occurred_at=datetime.combine(
                    TODAY - timedelta(days=n), datetime.min.time(), tzinfo=UTC
                ),
                lines=[OrderLine(dish_sku="PANEER_BUTTER_MASALA", qty=D("40"))],
            )
            for n in range(1, 15)
        ]
        await brain_store.store_orders(db_session, r.id, orders)
        await brain_store.rebuild_usage(
            db_session, r.id, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
        )

        # Modest paneer stock, comfortably usable.
        db_session.add(
            StockSnapshot(
                restaurant_id=r.id,
                item_id=items[(r.id, "paneer")].id,
                qty=D("6"),
                expires_on=TODAY + timedelta(days=6),
                taken_at=datetime(2026, 8, 1, 6, 0, tzinfo=UTC),
            )
        )
    await db_session.flush()
    return {"restaurants": restaurants, "items": items}


async def _surplus_listing(db_session, redis, market, *, days_of_life=2, qty="5"):
    """The seller has too much paneer and it dies tomorrow."""
    seller = market["restaurants"][1]
    reserve = surplus_reserve_minor("paneer", D(qty), days_of_life)
    return await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seller.id,
        kind=ListingKind.SURPLUS,
        item_id=market["items"][(seller.id, "paneer")].id,
        qty=D(qty),
        unit="kg",
        reserve_minor=reserve,
        currency="INR",
        closes_in_seconds=30,
    )


# ==========================================================================
# The deliberator itself
# ==========================================================================


async def test_rule_deliberator_satisfies_the_interface():
    assert isinstance(RuleDeliberator(), Deliberator)


async def test_it_abstains_on_an_item_it_never_cooks_with():
    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="Cafe Alpha",
        listing_id="l1",
        kind="SURPLUS",
        item_sku="paneer",
        item_name="Paneer",
        qty=D("15"),
        unit="kg",
        my_avg_daily_usage=D("0"),
        proposed_bid_minor=100_000,
        reference_price_minor=480_000,
    )
    d = await RuleDeliberator().decide(ctx)
    assert d.act is Act.ABSTAIN
    assert "unused_item" in d.tags


async def test_it_turns_down_a_bargain_it_cannot_eat_in_time():
    """The most interesting thing an agent can say on screen: cheap, and still
    the wrong buy."""
    from app.agents.rules import PERSONALITIES

    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="Cafe Alpha",
        listing_id="l1",
        kind="SURPLUS",
        item_sku="paneer",
        item_name="Paneer",
        qty=D("15"),
        unit="kg",
        my_avg_daily_usage=D("1"),  # 15 days to get through 15kg
        listing_days_of_life=D("1"),
        proposed_bid_minor=120_000,
        reference_price_minor=480_000,
    )
    d = await RuleDeliberator(PERSONALITIES["cautious"]).decide(ctx)
    assert d.act is Act.ABSTAIN
    assert "spoils_too_soon" in d.tags
    assert "waste" in d.reasoning


async def test_it_will_not_sell_stock_it_does_not_have():
    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="Cafe Alpha",
        listing_id="l1",
        kind="SHORTAGE",
        item_sku="paneer",
        item_name="Paneer",
        qty=D("15"),
        unit="kg",
        my_stock_qty=D("3"),
        my_avg_daily_usage=D("2"),
        proposed_bid_minor=500_000,
    )
    d = await RuleDeliberator().decide(ctx)
    assert d.act is Act.ABSTAIN
    assert "insufficient_stock" in d.tags


async def test_it_will_not_sell_itself_short():
    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="Cafe Alpha",
        listing_id="l1",
        kind="SHORTAGE",
        item_sku="paneer",
        item_name="Paneer",
        qty=D("14"),
        unit="kg",
        my_stock_qty=D("15"),
        my_avg_daily_usage=D("3"),
        proposed_bid_minor=500_000,
    )
    d = await RuleDeliberator().decide(ctx)
    assert d.act is Act.ABSTAIN
    assert "would_leave_us_short" in d.tags


async def test_reasoning_is_specific_enough_to_put_on_screen():
    from app.agents.rules import PERSONALITIES

    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="Cafe Alpha",
        listing_id="l1",
        kind="SURPLUS",
        item_sku="paneer",
        item_name="Paneer",
        # 6kg at 4kg/day is 1.5 days of eating, and the food has 2 — a share a
        # kitchen can genuinely finish. (15kg would need 3.75 days and refusing
        # it is the CORRECT answer, which is why this used to fail.)
        qty=D("6"),
        unit="kg",
        my_avg_daily_usage=D("4"),
        my_days_of_cover=D("1.5"),
        listing_days_of_life=D("2"),
        proposed_bid_minor=200_000,
        reference_price_minor=480_000,
    )
    # Explicit personality: personality_for("r1") happens to be the cautious
    # one, which correctly refuses a 2-day lot. Pin it so the test checks the
    # reasoning text, not the personality lottery.
    d = await RuleDeliberator(PERSONALITIES["balanced"]).decide(ctx)
    assert d.act is Act.BID
    assert "Paneer" in d.reasoning and "₹" in d.reasoning
    assert len(d.reasoning) > 40


async def test_personalities_are_stable_for_the_same_restaurant():
    """The demo must be reproducible — the same kitchen behaves the same way
    on every run."""
    assert personality_for("abc-123").key == personality_for("abc-123").key


async def test_free_text_is_truncated_before_it_reaches_a_model():
    """Judge mode takes typed input. Nobody pastes an essay into our prompt."""
    ctx = AgentContext(
        restaurant_id="r1",
        restaurant_name="A",
        listing_id="l1",
        kind="SURPLUS",
        item_sku="paneer",
        item_name="Paneer",
        qty=D("1"),
        unit="kg",
        note="x" * 5000,
    )
    assert len(ctx.safe_note()) <= 280


# ==========================================================================
# P5-05 — the full autonomous cycle
# ==========================================================================


async def test_a_surplus_listing_draws_bids_from_several_agents(
    db_session, redis, market
):
    """P5-05: surplus detected → listed → agents bid → winner, no human input."""
    listing = await _surplus_listing(db_session, redis, market, days_of_life=1)

    turns = await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )

    assert len(turns) == 5, "every restaurant except the seller should look"
    bidders = [t for t in turns if t.bid]
    assert len(bidders) >= 3, f"expected 3+ bids, got {len(bidders)}"

    result = await exchange_service.close_listing(
        db_session, redis, listing_id=listing.id
    )
    assert result.winner_bid_id is not None

    winner = await db_session.get(Bid, result.winner_bid_id)
    assert winner.price_minor >= listing.reserve_minor


async def test_the_seller_never_bids_on_its_own_listing(db_session, redis, market):
    listing = await _surplus_listing(db_session, redis, market)
    turns = await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )
    assert all(t.restaurant_id != listing.restaurant_id for t in turns)


async def test_agents_do_not_all_bid_the_same_number(db_session, redis, market):
    """Six identical bids is a dull twenty seconds of demo — and usually a bug."""
    listing = await _surplus_listing(db_session, redis, market, days_of_life=3)
    turns = await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )
    prices = {t.bid_price_minor for t in turns if t.bid}
    assert len(prices) >= 2, f"all agents bid the same: {prices}"


async def test_every_decision_is_written_to_the_audit_trail(db_session, redis, market):
    """Including abstentions. "We looked and said no" is the most interesting
    thing on the reasoning panel."""
    listing = await _surplus_listing(db_session, redis, market)
    turns = await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )

    rows = (
        (
            await db_session.execute(
                select(AgentDecision).where(AgentDecision.listing_id == listing.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == len(turns)
    assert all(r.reasoning for r in rows), "a decision with no reasoning is useless"
    assert all(r.node == "deliberate" for r in rows)
    assert {r.output_jsonb["act"] for r in rows} <= {"bid", "abstain"}


async def test_the_audit_row_records_which_deliberator_ran(db_session, redis, market):
    """So a write-up can never accidentally claim a model made a decision the
    rules engine made."""
    listing = await _surplus_listing(db_session, redis, market)
    await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )
    row = (
        (
            await db_session.execute(
                select(AgentDecision).where(AgentDecision.listing_id == listing.id)
            )
        )
        .scalars()
        .first()
    )
    assert row.output_jsonb["deliberator"] == "rules"
    assert row.output_jsonb["model"] is None


async def test_a_bid_never_breaks_the_exchange_rules(db_session, redis, market):
    """Whatever an agent decides, the bid that lands must be legal."""
    listing = await _surplus_listing(db_session, redis, market)
    await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )
    bids = (
        (await db_session.execute(select(Bid).where(Bid.listing_id == listing.id)))
        .scalars()
        .all()
    )
    for b in bids:
        assert b.price_minor >= listing.reserve_minor
        assert b.restaurant_id != listing.restaurant_id
        assert b.currency == listing.currency


async def test_one_broken_agent_does_not_stop_the_market(db_session, redis, market):
    """Five working kitchens beat none."""

    class Exploding(RuleDeliberator):
        @property
        def name(self) -> str:
            return "exploding"

        async def decide(self, ctx):
            if ctx.restaurant_name == "Cafe Bravo":
                raise RuntimeError("this agent is having a bad day")
            return await super().decide(ctx)

    listing = await _surplus_listing(db_session, redis, market)
    turns = await run_market_round(
        db_session,
        redis,
        Exploding(),
        listing_id=listing.id,
        today=TODAY,
        restaurant_ids=[r.id for r in market["restaurants"]],
    )
    assert len(turns) == 4, "the other four should carry on"


async def test_consumer_group_names_are_per_restaurant(market):
    """One group per restaurant is what makes every agent see every listing."""
    ids = [r.id for r in market["restaurants"]]
    groups = {group_for(i) for i in ids}
    assert len(groups) == len(ids)
    assert all(g.startswith("agent:") for g in groups)


async def test_a_closed_listing_is_ignored(db_session, redis, market):
    listing = await _surplus_listing(db_session, redis, market)
    await exchange_service.close_listing(db_session, redis, listing_id=listing.id)
    turn = await consider_listing(
        db_session,
        redis,
        RuleDeliberator(),
        restaurant_id=market["restaurants"][0].id,
        listing_id=listing.id,
        today=TODAY,
    )
    assert turn is None


# ==========================================================================
# Who even gets asked
# ==========================================================================


class TestOnlyKitchensThatCookWithItAreAsked:
    """⚠️ THE MARKET USED TO ASK EVERY RESTAURANT IN THE DATABASE.

    Fine with six seeded kitchens. Wrong the moment real people signed up:
    someone who registers and abandons setup has no ingredients at all, so the
    only answer their agent can give is "no". They appeared by name in every
    judge-mode result, and each pointless question costs a model call.
    """

    async def test_a_kitchen_with_no_ingredients_is_not_asked(
        self, db_session, redis, market
    ):
        """The abandoned-signup case, which is what prompted this."""
        stranger = Restaurant(name="signed up and never finished")
        db_session.add(stranger)
        await db_session.flush()

        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        turns = await run_market_round(
            db_session, redis, RuleDeliberator(), listing_id=listing.id, today=TODAY
        )

        asked = {t.restaurant_id for t in turns}
        assert stranger.id not in asked, (
            "a kitchen with no ingredients cannot help and must not be asked"
        )
        # ⚠️ NOT a count. Without `restaurant_ids` this reaches every kitchen
        # in the database, including the seeded demo ones — the very thing the
        # docstring warns about. So assert the INVARIANT instead: everyone
        # asked cooks with paneer. That holds whatever else is in there.
        for rid in asked:
            has_it = (
                await db_session.execute(
                    select(Item).where(Item.restaurant_id == rid, Item.sku == "paneer")
                )
            ).scalar_one_or_none()
            assert has_it is not None, f"{rid} was asked but does not cook with paneer"
        assert market["restaurants"][0].id in asked, "the seeded kitchens still answer"

    async def test_a_kitchen_that_cooks_with_it_is_still_asked(
        self, db_session, redis, market, book
    ):
        """The rule must not lock real kitchens out — that was the whole
        objection to hard-coding a list of six."""
        newcomer = Restaurant(name="Bombay Canteen")
        db_session.add(newcomer)
        await db_session.flush()
        db_session.add(
            Item(
                restaurant_id=newcomer.id,
                sku="paneer",
                name="Paneer",
                unit=book.units["paneer"],
                shelf_life_days=book.shelf_life_days["paneer"],
            )
        )
        await db_session.flush()

        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        turns = await run_market_round(
            db_session, redis, RuleDeliberator(), listing_id=listing.id, today=TODAY
        )

        assert newcomer.id in {t.restaurant_id for t in turns}, (
            "a real kitchen that cooks with paneer must join the market"
        )

    async def test_a_kitchen_that_cooks_with_something_else_is_not_asked(
        self, db_session, redis, market, book
    ):
        """Only paneer is on offer. A bakery has no opinion about paneer."""
        bakery = Restaurant(name="Only Bakes Bread")
        db_session.add(bakery)
        await db_session.flush()
        db_session.add(
            Item(
                restaurant_id=bakery.id,
                sku="flour",
                name="Flour",
                unit="kg",
                shelf_life_days=90,
            )
        )
        await db_session.flush()

        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        turns = await run_market_round(
            db_session, redis, RuleDeliberator(), listing_id=listing.id, today=TODAY
        )
        assert bakery.id not in {t.restaurant_id for t in turns}

    async def test_an_empty_shelf_still_gets_asked_to_buy(
        self, db_session, redis, market
    ):
        """⚠️ THE RULE IS "COOKS WITH IT", NOT "HAS SOME", AND THIS IS WHY.

        On a SURPLUS listing the answerers are BUYERS. A kitchen with an empty
        paneer shelf is the best customer there is — filtering on stock would
        have thrown away exactly the kitchen most likely to bid.
        """
        empty = market["restaurants"][5]
        await db_session.execute(
            StockSnapshot.__table__.delete().where(
                StockSnapshot.restaurant_id == empty.id
            )
        )
        await db_session.flush()

        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        turns = await run_market_round(
            db_session, redis, RuleDeliberator(), listing_id=listing.id, today=TODAY
        )
        assert empty.id in {t.restaurant_id for t in turns}, (
            "a buyer with nothing on the shelf must still be offered the food"
        )


class TestAKitchenIsNotAskedTwiceOnOneListing:
    """⚠️ THE BUG SAMRAT SPOTTED ON PRODUCTION.

    `tick_once` re-runs a round over every OPEN auction on every tick, which is
    right — an agent that lost one parcel deserves a look at the next. Applied
    to the same listing it asked a kitchen that had already bid to decide again
    every ten seconds, so `agent_decisions` held Cafe Alpha saying "we have
    enough stock to spare" directly above an abstain on the SAME listing. It
    reads as an agent changing its mind, and it costs a model call per kitchen
    per tick.
    """

    async def test_a_live_bidder_is_not_asked_again(self, db_session, redis, market):
        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        ids = [r.id for r in market["restaurants"]]

        first = await run_market_round(
            db_session,
            redis,
            RuleDeliberator(),
            listing_id=listing.id,
            today=TODAY,
            restaurant_ids=ids,
        )
        bidders = {t.restaurant_id for t in first if t.bid}
        assert bidders, "need at least one bid for this test to mean anything"

        second = await run_market_round(
            db_session,
            redis,
            RuleDeliberator(),
            listing_id=listing.id,
            today=TODAY,
            restaurant_ids=ids,
        )
        asked_again = {t.restaurant_id for t in second}
        assert not (bidders & asked_again), (
            "a kitchen holding a live bid was asked to decide all over again"
        )

    async def test_only_the_live_bidders_drop_out(self, db_session, redis, market):
        """⚠️ THE EXACT INVARIANT, rather than "somebody abstained".

        This first asserted that an abstaining kitchen gets another look, and
        failed — in this fixture every kitchen bids, so there was no abstainer
        and the test was checking its own premise rather than the code. The
        rule that actually matters is subtractive: round two asks everyone
        round one asked, MINUS whoever now holds a live bid. Re-looking stays
        the default; only a standing "yes" is left alone.
        """
        listing = await _surplus_listing(db_session, redis, market, days_of_life=1)
        ids = [r.id for r in market["restaurants"]]

        first = await run_market_round(
            db_session,
            redis,
            RuleDeliberator(),
            listing_id=listing.id,
            today=TODAY,
            restaurant_ids=ids,
        )
        asked_first = {t.restaurant_id for t in first}
        bidders = {t.restaurant_id for t in first if t.bid}
        assert bidders, "need at least one bid for this test to mean anything"

        second = await run_market_round(
            db_session,
            redis,
            RuleDeliberator(),
            listing_id=listing.id,
            today=TODAY,
            restaurant_ids=ids,
        )
        assert {t.restaurant_id for t in second} == asked_first - bidders
