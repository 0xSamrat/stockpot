"""THE WHOLE CHAIN, IN ONE GO. No step done by hand.

Written on 31 Jul after a fair question: "you said nobody touches anything —
did you ever run a success flow end to end?" The answer was no. Both halves
were well tested and the join between them had never run once.

    real orders + stock
        -> brain tick          finds what is spoiling
        -> signals
        -> publish             turns a signal into an auction      <- was MISSING
        -> agents deliberate   six kitchens decide for themselves
        -> bids
        -> close               deterministic winner
        -> delivery code       issued, hashed
        -> en route            2-hour window opens
        -> code verified       seller proves they turned up
        -> inspection          12 of 15kg accepted
        -> charge              idempotent, partial, under the cap
        -> ledger              buyer debited, seller's payable recorded

The only human acts are the ones that must be human: approving a budget with a
passkey, and a seller physically arriving with food.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.agents import RuleDeliberator
from app.agents.runner import run_market_round
from app.brain import store as brain_store
from app.brain import tick
from app.brain.publish import publish_signals
from app.brain.recipes import default_recipe_book
from app.clients.inventory import Order, OrderLine
from app.delivery import (
    Outcome,
    issue_code,
    mark_enroute,
    record_inspection,
    verify_delivery_code,
)
from app.exchange import service as exchange_service
from app.exchange.state import ListingStatus
from app.models import (
    AgentDecision,
    Bid,
    Charge,
    Item,
    LedgerEntry,
    Restaurant,
    Signal,
    StockSnapshot,
)
from app.settlement import bind_mandate, charge_for_delivery, open_authorisation
from app.settlement.fees import split_charge
from tests.fakes.prava import FakePravaClient

D = Decimal
TODAY = date(2026, 8, 1)
# ONE instant shared by publishing and bidding.
#
# These tests used to publish at midnight on TODAY and then bid against the
# WALL CLOCK. That worked only while TODAY was still in the future; at
# midnight on 1 Aug real time caught up and every bid was refused with "the
# bidding window has closed". Pin both ends to the same clock and the tests
# are true whenever they are run.
AT = datetime.combine(TODAY, datetime.min.time(), tzinfo=UTC)
OWNER = "e2e-owner"


@pytest.fixture
async def six_kitchens(db_session):
    """Six restaurants with two weeks of real trading history.

    One of them — Cafe Alpha — is sitting on 30kg of paneer that dies tomorrow.
    Nothing is told to list it; the brain has to work that out.
    """
    book = default_recipe_book()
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

        await brain_store.store_orders(
            db_session,
            r.id,
            [
                Order(
                    provider_order_id=f"{r.id}-o{n}",
                    occurred_at=datetime.combine(
                        TODAY - timedelta(days=n), datetime.min.time(), tzinfo=UTC
                    ),
                    lines=[OrderLine(dish_sku="PANEER_BUTTER_MASALA", qty=D("40"))],
                )
                for n in range(1, 15)
            ],
        )
        await brain_store.rebuild_usage(
            db_session, r.id, book=book, since=datetime(2026, 7, 1, tzinfo=UTC)
        )

        # Everyone holds a modest, healthy amount...
        qty, expires = D("12"), TODAY + timedelta(days=6)
        if name == "Cafe Alpha":
            # ...except Alpha, who over-ordered. It dies in two days, and the
            # surplus is a size another busy kitchen can actually absorb.
            # A lot nobody can eat in time is correctly refused by everyone —
            # see the LOT SIZE finding in docs/05-RISKS.md.
            qty, expires = D("30"), TODAY + timedelta(days=2)
        db_session.add(
            StockSnapshot(
                restaurant_id=r.id,
                item_id=items[(r.id, "paneer")].id,
                qty=qty,
                expires_on=expires,
                taken_at=datetime(2026, 8, 1, 6, 0, tzinfo=UTC),
            )
        )
    await db_session.flush()
    return {"restaurants": restaurants, "items": items, "book": book}


async def test_the_whole_chain_runs_without_anyone_touching_it(
    db_session, redis, six_kitchens
):
    """THE test. Every earlier test proved one link. This proves the chain."""
    alpha = six_kitchens["restaurants"][1]
    everyone = [r.id for r in six_kitchens["restaurants"]]
    prava = FakePravaClient(cap_minor=2_000_000)

    # --- 1. the brain notices, on its own ------------------------------
    results = await tick.tick_all(db_session, today=TODAY, book=six_kitchens["book"])
    emitted = sum(r.emitted for r in results)
    assert emitted >= 1, "the brain saw nothing worth trading"

    signals = (
        (
            await db_session.execute(
                select(Signal).where(Signal.restaurant_id == alpha.id)
            )
        )
        .scalars()
        .all()
    )
    assert any(s.kind == "SURPLUS" for s in signals), (
        "Alpha is sitting on 30kg dying tomorrow and the brain did not flag it"
    )

    # --- 2. the signal becomes an auction -------------------------------
    published = await publish_signals(
        db_session,
        redis,
        restaurant_id=alpha.id,
        closes_in_seconds=30,
        now=AT,
    )
    listed = [p for p in published if p.listed]
    assert listed, f"no signal became a listing: {published}"

    surplus = next(p for p in listed if p.kind == "SURPLUS")
    listing_id = surplus.listing_id

    # The signal is consumed, so the next tick will not list it again.
    consumed = (
        await db_session.execute(select(Signal).where(Signal.id == surplus.signal_id))
    ).scalar_one()
    assert consumed.consumed_at is not None

    # --- 3. the owner authorises a budget (the ONE human step) ----------
    await open_authorisation(
        db_session,
        prava,
        listing_id=listing_id,
        owner_user_id=OWNER,
        owner_email="owner@example.com",
        cap_minor=2_000_000,
        currency="INR",
    )
    await bind_mandate(db_session, prava, listing_id=listing_id, owner_user_id=OWNER)

    # --- 4. agents decide for themselves --------------------------------
    turns = await run_market_round(
        db_session,
        redis,
        RuleDeliberator(),
        listing_id=listing_id,
        today=TODAY,
        now=AT,
        restaurant_ids=everyone,
    )
    bidders = [t for t in turns if t.bid]
    assert len(bidders) >= 2, (
        f"only {len(bidders)} agents bid: {[t.decision.reasoning for t in turns]}"
    )

    # Every decision, bid or not, is on the record.
    decisions = (
        (
            await db_session.execute(
                select(AgentDecision).where(AgentDecision.listing_id == listing_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(decisions) == len(turns)
    assert all(d.reasoning for d in decisions)

    # --- 5. the auction clears ------------------------------------------
    listing = await exchange_service.close_listing(
        db_session, redis, listing_id=listing_id
    )
    assert listing.status == ListingStatus.CLOSED
    assert listing.winner_bid_id is not None
    winner = await db_session.get(Bid, listing.winner_bid_id)
    assert winner.price_minor >= listing.reserve_minor

    # The winner really is the highest bid — ascending auction.
    all_bids = (
        (await db_session.execute(select(Bid).where(Bid.listing_id == listing_id)))
        .scalars()
        .all()
    )
    assert winner.price_minor == max(b.price_minor for b in all_bids)

    # --- 6. delivery ------------------------------------------------------
    code = await issue_code(db_session, listing_id=listing_id)
    await mark_enroute(db_session, listing_id=listing_id)
    verification = await verify_delivery_code(
        db_session, listing_id=listing_id, code=code
    )
    assert verification.ok

    # Only 80% of it was usable on arrival.
    part = (listing.qty * D("0.8")).quantize(D("0.001"))
    await record_inspection(
        db_session,
        listing_id=listing_id,
        outcome=Outcome.PARTIAL,
        accepted_qty=part,
    )

    # --- 7. money moves ---------------------------------------------------
    outcome = await charge_for_delivery(db_session, prava, listing_id=listing_id)
    assert outcome.succeeded, outcome.charge.failure_reason

    expected = int(winner.price_minor * part / listing.qty)
    assert outcome.charge.amount_minor == expected
    assert outcome.charge.amount_minor < winner.price_minor, "partial must cost less"

    # --- 8. and it is recorded on every side -------------------------------
    #
    # ⚠️ CHANGED 2 AUG when Stockpot started keeping a fee. This used to assert
    # every entry equalled the charge, which quietly meant "the seller receives
    # 100%". Now it checks the money adds up: the buyer is debited exactly what
    # they were charged, and the seller's lines net to that minus the fee.
    entries = (
        (
            await db_session.execute(
                select(LedgerEntry).where(LedgerEntry.listing_id == listing_id)
            )
        )
        .scalars()
        .all()
    )
    assert {e.direction for e in entries} == {"debit", "credit"}

    split = split_charge(outcome.charge.amount_minor)
    paid_by_buyer = next(e for e in entries if e.kind == "purchase")
    assert paid_by_buyer.amount_minor == outcome.charge.amount_minor

    seller_id = paid_by_buyer.restaurant_id
    owed_to_seller = sum(
        e.amount_minor if e.direction == "credit" else -e.amount_minor
        for e in entries
        if e.restaurant_id != seller_id
    )
    assert owed_to_seller == split.net_minor

    # --- 9. and it cannot happen twice ------------------------------------
    again = await charge_for_delivery(db_session, prava, listing_id=listing_id)
    assert not again.called_prava
    charges = (
        (
            await db_session.execute(
                select(Charge).where(Charge.listing_id == listing_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(charges) == 1


async def test_a_second_brain_tick_does_not_relist_the_same_food(
    db_session, redis, six_kitchens
):
    """Without `consumed_at` being set by the publisher, every tick would post
    the same paneer again and the market would fill with duplicates."""
    alpha = six_kitchens["restaurants"][1]
    at = AT

    await tick.tick_all(db_session, today=TODAY, book=six_kitchens["book"])
    first = await publish_signals(db_session, redis, restaurant_id=alpha.id, now=at)
    assert [p for p in first if p.listed]

    await tick.tick_all(db_session, today=TODAY, book=six_kitchens["book"])
    second = await publish_signals(db_session, redis, restaurant_id=alpha.id, now=at)
    assert not [p for p in second if p.listed], "the same food was listed twice"


async def test_an_item_with_no_reference_price_is_skipped_not_listed(
    db_session, redis, six_kitchens
):
    """Better to list nothing than to invent a price and let agents bid against
    a fiction."""
    alpha = six_kitchens["restaurants"][1]
    exotic = Item(
        restaurant_id=alpha.id,
        sku="saffron",
        name="Saffron",
        unit="kg",
        shelf_life_days=2,
        reorder_lead_time_days=3,
    )
    db_session.add(exotic)
    await db_session.flush()
    db_session.add(
        Signal(
            restaurant_id=alpha.id,
            item_id=exotic.id,
            kind="SURPLUS",
            day=TODAY,
            qty=D("2"),
            days_of_cover=D("99"),
            days_of_life=D("1"),
        )
    )
    await db_session.flush()

    published = await publish_signals(db_session, redis, restaurant_id=alpha.id)
    saffron = next(p for p in published if p.sku == "saffron")
    assert not saffron.listed
    assert saffron.skipped_reason == "no reference price"


async def test_a_lot_too_big_for_one_buyer_is_split_and_clears(
    db_session, redis, six_kitchens
):
    """THE PARCEL TEST.

    Before parcels: a 28kg lot with one day left drew ZERO bids, because no
    single kitchen could eat it in time and every agent correctly refused.
    Split into shares, several kitchens each take one.
    """
    alpha = six_kitchens["restaurants"][1]
    everyone = [r.id for r in six_kitchens["restaurants"]]
    at = AT

    # Make Alpha's lot far too big for anyone: 60kg, dying tomorrow.
    from sqlalchemy import delete

    await db_session.execute(
        delete(StockSnapshot).where(StockSnapshot.restaurant_id == alpha.id)
    )
    db_session.add(
        StockSnapshot(
            restaurant_id=alpha.id,
            item_id=six_kitchens["items"][(alpha.id, "paneer")].id,
            qty=D("60"),
            expires_on=TODAY + timedelta(days=1),
            taken_at=datetime(2026, 8, 1, 6, 0, tzinfo=UTC),
        )
    )
    await db_session.flush()

    await tick.tick_all(db_session, today=TODAY, book=six_kitchens["book"])
    published = await publish_signals(
        db_session, redis, restaurant_id=alpha.id, closes_in_seconds=30, now=at
    )
    listed = [p for p in published if p.listed and p.kind == "SURPLUS"]

    assert len(listed) > 1, f"a 60kg one-day lot was not split: {published}"

    # Nothing invented, nothing lost.
    from app.models import Listing as L

    group = (
        (
            await db_session.execute(
                select(L).where(L.id.in_([p.listing_id for p in listed]))
            )
        )
        .scalars()
        .all()
    )
    assert len({g.parcel_group_id for g in group}) == 1, "parcels are not linked"
    assert {g.parcel_count for g in group} == {len(listed)}
    assert sorted(g.parcel_index for g in group) == list(range(1, len(listed) + 1))

    signal_qty = next(
        s.qty
        for s in (
            await db_session.execute(
                select(Signal).where(Signal.restaurant_id == alpha.id)
            )
        )
        .scalars()
        .all()
        if s.kind == "SURPLUS"
    )
    # Listed quantity never EXCEEDS the lot. It may be less: anything this
    # market cannot eat in time is deliberately not listed rather than posted
    # as an auction that will never clear.
    assert sum(g.qty for g in group) <= signal_qty, "parcels exceed the lot"

    # Price per kg must be the same across parcels — buyers pick a size, not a
    # deal.
    per_kg = {(g.reserve_minor / float(g.qty)) // 1 for g in group}
    assert len(per_kg) <= 2, f"parcels priced inconsistently: {per_kg}"

    # --- agents bid, parcel by parcel --------------------------------------
    winners = []
    for parcel in sorted(group, key=lambda g: g.parcel_index):
        await run_market_round(
            db_session,
            redis,
            RuleDeliberator(),
            listing_id=parcel.id,
            today=TODAY,
            now=at,
            restaurant_ids=everyone,
        )
        closed = await exchange_service.close_listing(
            db_session, redis, listing_id=parcel.id
        )
        if closed.winner_bid_id:
            w = await db_session.get(Bid, closed.winner_bid_id)
            winners.append(w.restaurant_id)

    assert winners, "the split lot still drew no bids at all"
    assert len(set(winners)) > 1, (
        f"one kitchen won every parcel: {len(winners)} parcels, "
        f"{len(set(winners))} distinct winners"
    )
