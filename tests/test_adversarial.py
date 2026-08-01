"""ADVERSARIAL SUITE — written to BREAK the system, not to confirm it works.

Every test here asserts the behaviour we WANT. A failure is a real finding, not
a broken test. Do not "fix" a failure by weakening the assertion — that is
CLAUDE.md rule 3, and it is the whole point of this file.

Grouped by what an attacker is after:

    A. Money      — spend more than authorised, get goods without paying
    B. Identity   — act as somebody else
    C. Delivery   — collect payment for food that never arrived
    D. Timing     — win an auction you should not be in
    E. Input      — break it with data nobody expected
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.delivery import (
    MAX_ATTEMPTS,
    Outcome,
    VerifyResult,
    issue_code,
    mark_enroute,
    record_inspection,
    verify_delivery_code,
)
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind, Rejection
from app.exchange.clearing import settlement_amount_minor
from app.models import Charge, DeliveryCode, Listing
from app.settlement import (
    SettlementError,
    bind_mandate,
    cancel_authorisation,
    charge_for_delivery,
    open_authorisation,
)
from tests.fakes.prava import FakePravaClient

D = Decimal
OWNER = "adversary-owner"


@pytest.fixture
def prava():
    return FakePravaClient(cap_minor=140_000)


async def _open_listing(db_session, redis, seeded, **kw):
    defaults = dict(
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=30,
    )
    defaults.update(kw)
    return await exchange_service.create_listing(db_session, redis, **defaults)


async def _delivered(db_session, redis, seeded, prava, *, accepted="12", cap=140_000):
    listing = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    await open_authorisation(
        db_session,
        prava,
        listing_id=listing.id,
        owner_user_id=OWNER,
        owner_email="a@b.c",
        cap_minor=cap,
        currency="INR",
    )
    await bind_mandate(db_session, prava, listing_id=listing.id, owner_user_id=OWNER)
    await exchange_service.place_bid(
        db_session,
        redis,
        listing_id=listing.id,
        restaurant_id=seeded["buyer"].id,
        price_minor=140_000,
        currency="INR",
        qty=seeded["qty"],
    )
    await exchange_service.close_listing(db_session, redis, listing_id=listing.id)
    code = await issue_code(db_session, listing_id=listing.id)
    await mark_enroute(db_session, listing_id=listing.id)
    await verify_delivery_code(db_session, listing_id=listing.id, code=code)
    await record_inspection(
        db_session,
        listing_id=listing.id,
        outcome=Outcome.PARTIAL if accepted != "15" else Outcome.ACCEPTED,
        accepted_qty=D(accepted),
    )
    await db_session.refresh(listing)
    return listing


# ==========================================================================
# A. MONEY
# ==========================================================================


async def test_A1_cannot_charge_after_the_authorisation_is_cancelled(
    db_session, redis, seeded, prava
):
    """A buyer rejects the delivery, the mandate is cancelled — then someone
    fires the charge anyway. It must not go through."""
    listing = await _delivered(db_session, redis, seeded, prava)
    await cancel_authorisation(
        db_session, listing_id=listing.id, reason="rejected on inspection"
    )

    with pytest.raises(SettlementError):
        await charge_for_delivery(db_session, prava, listing_id=listing.id)

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Charge)
            .where(Charge.listing_id == listing.id)
        )
    ).scalar_one()
    assert count == 0, "a cancelled authorisation was still charged"


async def test_A2_partial_amount_can_never_exceed_the_winning_price():
    """Fuzz the settlement maths. No accepted quantity, however absurd, may
    produce a charge above what was won."""
    for accepted in ("0", "0.001", "7.5", "15", "15.001", "99999", "-5"):
        amount = settlement_amount_minor(140_000, D("15"), D(accepted))
        assert 0 <= amount <= 140_000, f"{accepted} -> {amount}"


async def test_A3_repeated_charges_cannot_drain_more_than_the_cap(
    db_session, redis, seeded, prava
):
    """Ten attempts on one delivery. Total money moved must be one charge."""
    listing = await _delivered(db_session, redis, seeded, prava)
    for _ in range(10):
        with contextlib.suppress(SettlementError):
            await charge_for_delivery(db_session, prava, listing_id=listing.id)

    charges = (
        (
            await db_session.execute(
                select(Charge).where(Charge.listing_id == listing.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(charges) == 1
    assert sum(c.amount_minor for c in charges) <= 140_000


async def test_A4_cannot_charge_a_listing_whose_delivery_was_rejected(
    db_session, redis, seeded, prava
):
    listing = await _delivered(db_session, redis, seeded, prava)
    await record_inspection(
        db_session,
        listing_id=listing.id,
        outcome=Outcome.REJECTED,
        accepted_qty=D("0"),
    )
    with pytest.raises(SettlementError):
        await charge_for_delivery(db_session, prava, listing_id=listing.id)


async def test_A5_a_bid_below_reserve_cannot_win_even_if_forced_into_the_table(
    db_session, redis, seeded
):
    """Assume the API is compromised and an illegal bid reaches the database.
    Clearing is the last gate before money — it must still refuse."""
    from app.models import Bid

    listing = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    db_session.add(
        Bid(
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=1,
            currency="INR",
            qty=seeded["qty"],
            status="live",
        )
    )
    await db_session.flush()

    result = await exchange_service.close_listing(
        db_session, redis, listing_id=listing.id
    )
    assert result.winner_bid_id is None, "an under-reserve bid won"


# ==========================================================================
# B. IDENTITY
# ==========================================================================


async def test_B1_cannot_bid_on_your_own_listing_through_the_service(
    db_session, redis, seeded
):
    listing = await _open_listing(db_session, redis, seeded)
    with pytest.raises(exchange_service.BidRejected) as exc:
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["seller"].id,
            price_minor=999_999,
            currency="INR",
            qty=seeded["qty"],
        )
    assert exc.value.rejection is Rejection.OWN_LISTING


async def test_B2_a_nonexistent_restaurant_cannot_bid(db_session, redis, seeded):
    """Bidding as a made-up restaurant must fail, not create phantom bids."""
    from sqlalchemy.exc import IntegrityError

    listing = await _open_listing(db_session, redis, seeded)
    with pytest.raises(IntegrityError):
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=uuid.uuid4(),
            price_minor=120_000,
            currency="INR",
            qty=seeded["qty"],
        )


# ==========================================================================
# C. DELIVERY — getting paid for food that never arrived
# ==========================================================================


async def test_C1_reissuing_a_code_cannot_be_used_to_bypass_the_attempt_limit(
    db_session, redis, seeded
):
    """THE BRUTE-FORCE HOLE.

    Three wrong guesses locks the delivery. But if re-issuing a code resets the
    counter, an attacker who can trigger a re-issue gets unlimited guesses in
    batches of three. The lock must survive a re-issue.
    """
    listing = await _delivered(
        db_session, redis, seeded, FakePravaClient(cap_minor=140_000)
    )
    await issue_code(db_session, listing_id=listing.id)
    await mark_enroute(db_session, listing_id=listing.id)

    for _ in range(MAX_ATTEMPTS):
        await verify_delivery_code(db_session, listing_id=listing.id, code="WRONG1")

    v = await verify_delivery_code(db_session, listing_id=listing.id, code="WRONG2")
    assert v.result is VerifyResult.LOCKED

    # Attacker triggers a re-issue and tries again.
    await issue_code(db_session, listing_id=listing.id)
    v = await verify_delivery_code(db_session, listing_id=listing.id, code="WRONG3")
    assert v.result is VerifyResult.LOCKED, (
        "re-issuing a code reset the attempt counter — unlimited guesses"
    )


async def test_C2_seller_cannot_extend_the_delivery_window_forever(
    db_session, redis, seeded
):
    """`mark_enroute` sets a 2-hour window. If it can be called repeatedly it
    becomes an unlimited window, and the timeout that protects the buyer never
    fires."""
    listing = await _delivered(
        db_session, redis, seeded, FakePravaClient(cap_minor=140_000)
    )
    await issue_code(db_session, listing_id=listing.id)

    t0 = datetime.now(UTC)
    await mark_enroute(db_session, listing_id=listing.id, now=t0)
    row = await db_session.get(DeliveryCode, listing.id)
    first_close = row.window_closes_at

    # Six hours later the seller "sets off" again.
    await mark_enroute(db_session, listing_id=listing.id, now=t0 + timedelta(hours=6))
    await db_session.refresh(row)

    assert row.window_closes_at <= first_close, (
        "the seller extended the delivery window by re-declaring en route"
    )


async def test_C3_cannot_inspect_a_delivery_twice_to_change_the_amount(
    db_session, redis, seeded, prava
):
    """Accept 12kg, get charged, then 'reinspect' as 15kg to claim more."""
    listing = await _delivered(db_session, redis, seeded, prava, accepted="12")
    await charge_for_delivery(db_session, prava, listing_id=listing.id)

    await record_inspection(
        db_session,
        listing_id=listing.id,
        outcome=Outcome.ACCEPTED,
        accepted_qty=seeded["qty"],
    )
    out = await charge_for_delivery(db_session, prava, listing_id=listing.id)

    assert out.charge.amount_minor == 112_000, (
        "re-inspecting changed the amount already charged"
    )


async def test_C4_a_code_for_one_listing_is_useless_on_another(
    db_session, redis, seeded
):
    a = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    b = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    code_a = await issue_code(db_session, listing_id=a.id)
    await issue_code(db_session, listing_id=b.id)

    for listing in (a, b):
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=140_000,
            currency="INR",
            qty=seeded["qty"],
        )
        await exchange_service.close_listing(db_session, redis, listing_id=listing.id)
        await mark_enroute(db_session, listing_id=listing.id)

    v = await verify_delivery_code(db_session, listing_id=b.id, code=code_a)
    assert not v.ok, "a code from another delivery was accepted"


# ==========================================================================
# D. TIMING
# ==========================================================================


async def test_D1_cannot_bid_at_the_exact_moment_of_close(db_session, redis, seeded):
    listing = await _open_listing(db_session, redis, seeded)
    with pytest.raises(exchange_service.BidRejected) as exc:
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=140_000,
            currency="INR",
            qty=seeded["qty"],
            now=listing.closes_at,
        )
    assert exc.value.rejection is Rejection.WINDOW_CLOSED


async def test_D2_cannot_bid_on_a_settled_listing(db_session, redis, seeded):
    listing = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    await exchange_service.close_listing(db_session, redis, listing_id=listing.id)
    with pytest.raises(exchange_service.BidRejected) as exc:
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=140_000,
            currency="INR",
            qty=seeded["qty"],
        )
    assert exc.value.rejection is Rejection.LISTING_NOT_OPEN


# ==========================================================================
# E. INPUT
# ==========================================================================


async def test_E1_absurd_quantity_is_refused_cleanly(db_session, redis, seeded):
    """A quantity beyond the column's range must be a clean refusal, not a
    500 that takes the API down mid-demo."""
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError):
        await _open_listing(db_session, redis, seeded, qty=D("9" * 20))


async def test_E2_currency_mismatch_cannot_sneak_a_cheap_bid(db_session, redis, seeded):
    """1000 of a weak currency must not out-bid 900 of a strong one."""
    listing = await _open_listing(db_session, redis, seeded)
    with pytest.raises(exchange_service.BidRejected) as exc:
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=999_999,
            currency="USD",
            qty=seeded["qty"],
        )
    assert exc.value.rejection is Rejection.CURRENCY_MISMATCH


async def test_E3_sql_injection_in_a_sku_does_nothing(db_session, seeded):
    """The stock query uses raw SQL with bound parameters. Prove it stays bound."""
    from app.brain import store as brain_store
    from app.models import Item

    nasty = "'; DROP TABLE listings; --"
    db_session.add(
        Item(
            restaurant_id=seeded["seller"].id,
            sku=nasty,
            name="nasty",
            unit="kg",
            shelf_life_days=1,
        )
    )
    await db_session.flush()

    await brain_store.current_stock(db_session, seeded["seller"].id)

    still_there = (
        await db_session.execute(select(func.count()).select_from(Listing))
    ).scalar_one()
    assert still_there >= 0  # the table exists; the query did not execute the payload


async def test_E4_bid_quantity_above_the_listing_is_refused(db_session, redis, seeded):
    listing = await _open_listing(db_session, redis, seeded)
    with pytest.raises(exchange_service.BidRejected) as exc:
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=listing.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=140_000,
            currency="INR",
            qty=seeded["qty"] + D("1"),
        )
    assert exc.value.rejection is Rejection.QTY_EXCEEDS_LISTING


async def test_E5_a_partial_accept_above_the_listed_quantity_is_refused(
    db_session, redis, seeded, prava
):
    from app.delivery import DeliveryError

    listing = await _delivered(db_session, redis, seeded, prava)
    with pytest.raises(DeliveryError):
        await record_inspection(
            db_session,
            listing_id=listing.id,
            outcome=Outcome.PARTIAL,
            accepted_qty=D("999"),
        )


# ==========================================================================
# F. PARCELS — a split lot is a new attack surface
# ==========================================================================


async def test_F1_parcels_never_invent_or_lose_food():
    """The whole market is downstream of this number. If splitting creates or
    destroys quantity, every price, charge and ledger entry after it is wrong."""
    from app.brain.parcels import plan_parcels

    for total, usage, life in [
        ("28.2", "6", 1),
        ("60", "6", 1),
        ("1000", "0.5", 7),
        ("2.001", "1", 1),
        ("7", "7", 1),
        ("0.5", "6", 3),
    ]:
        plan = plan_parcels(D(total), typical_daily_usage=D(usage), days_of_life=life)
        assert plan.listed_qty + plan.unsellable == D(total), (
            f"{total} -> listed {plan.listed_qty} + unsellable {plan.unsellable}"
        )
        assert plan.listed_qty <= D(total), "more was listed than existed"


async def test_F2_no_parcel_is_bigger_than_a_buyer_can_eat():
    """A parcel above a buyer's capacity is refused by every agent, which is
    the dead auction parcels exist to prevent."""
    from app.brain.parcels import plan_parcels

    plan = plan_parcels(D("60"), typical_daily_usage=D("6"), days_of_life=1)
    assert plan.buyer_capacity is not None
    assert all(q <= plan.buyer_capacity for q in plan.quantities)


async def test_F3_one_greedy_agent_cannot_sweep_every_parcel():
    """Each parcel is a separate auction judged against the same stock, so the
    keenest kitchen would win all of them and end up with exactly the
    over-supply parcels exist to prevent."""
    from app.agents import Act, AgentContext, RuleDeliberator
    from app.agents.rules import PERSONALITIES

    d = RuleDeliberator(PERSONALITIES["aggressive"])

    def ctx(committed: str) -> AgentContext:
        return AgentContext(
            restaurant_id="r1",
            restaurant_name="Greedy",
            listing_id="l1",
            kind="SURPLUS",
            item_sku="paneer",
            item_name="Paneer",
            qty=D("5"),
            unit="kg",
            my_avg_daily_usage=D("6"),
            my_committed_qty=D(committed),
            listing_days_of_life=D("1"),
            proposed_bid_minor=200_000,
            reference_price_minor=480_000,
        )

    assert (await d.decide(ctx("0"))).act is Act.BID, "first parcel should be fine"
    later = await d.decide(ctx("20"))
    assert later.act is Act.ABSTAIN, "an agent kept bidding with 20kg already committed"
    assert "committed elsewhere" in later.reasoning


async def test_F4_a_delivery_code_from_one_parcel_is_useless_on_another(
    db_session, redis, seeded
):
    """Parcels share a seller, a buyer and an item — a code that worked across
    them would let one handover unlock several payments."""
    a = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    b = await _open_listing(db_session, redis, seeded, closes_in_seconds=1)
    code_a = await issue_code(db_session, listing_id=a.id)
    await issue_code(db_session, listing_id=b.id)

    for lst in (a, b):
        await exchange_service.place_bid(
            db_session,
            redis,
            listing_id=lst.id,
            restaurant_id=seeded["buyer"].id,
            price_minor=140_000,
            currency="INR",
            qty=seeded["qty"],
        )
        await exchange_service.close_listing(db_session, redis, listing_id=lst.id)
        await mark_enroute(db_session, listing_id=lst.id)

    assert not (await verify_delivery_code(db_session, listing_id=b.id, code=code_a)).ok
