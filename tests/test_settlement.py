"""P6-02 to P6-05 — settlement.

The test that matters most is
`test_firing_the_same_confirmation_five_times_concurrently_charges_once`.
CLAUDE.md rule 5: "A retry must never double-charge. IMPORTANT: this is the one
thing judges will probe."
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.delivery import (
    Outcome,
    issue_code,
    mark_enroute,
    record_inspection,
    verify_delivery_code,
)
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.models import Charge, LedgerEntry, Mandate
from app.settlement import (
    SettlementError,
    bind_mandate,
    cancel_authorisation,
    charge_for_delivery,
    idempotency_reference,
    open_authorisation,
)
from app.settlement.fees import split_charge
from tests.fakes.prava import FakePravaClient

D = Decimal
OWNER = "owner-judges-cafe"


@pytest.fixture
def prava():
    return FakePravaClient(cap_minor=140_000)


@pytest.fixture
async def delivered(db_session, redis, seeded, prava):
    """A full trade: listed, won at Rs1,400, authorised, delivered 12 of 15kg."""
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    await open_authorisation(
        db_session,
        prava,
        listing_id=listing.id,
        owner_user_id=OWNER,
        owner_email="a@b.c",
        cap_minor=140_000,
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
        outcome=Outcome.PARTIAL,
        accepted_qty=D("12"),
    )
    await db_session.refresh(listing)
    return listing


# ==========================================================================
# P6-02 — the authorisation
# ==========================================================================


async def test_opening_an_authorisation_gives_a_passkey_url(
    db_session, redis, seeded, prava
):
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SHORTAGE,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=140_000,
        currency="INR",
    )
    mandate, url = await open_authorisation(
        db_session,
        prava,
        listing_id=listing.id,
        owner_user_id=OWNER,
        owner_email="a@b.c",
        cap_minor=140_000,
        currency="INR",
    )
    assert mandate.cap_minor == 140_000
    assert mandate.status == "pending"
    assert "collect.prava.space" in url


async def test_binding_activates_the_mandate(db_session, redis, seeded, prava):
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SHORTAGE,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=140_000,
        currency="INR",
    )
    await open_authorisation(
        db_session,
        prava,
        listing_id=listing.id,
        owner_user_id=OWNER,
        owner_email="a@b.c",
        cap_minor=140_000,
        currency="INR",
    )
    m = await bind_mandate(
        db_session, prava, listing_id=listing.id, owner_user_id=OWNER
    )
    assert m.status == "active"
    assert m.prava_mandate_id


# ==========================================================================
# P6-03 — idempotency. THE test judges will probe.
# ==========================================================================


async def test_a_confirmed_delivery_charges_the_partial_amount(
    db_session, delivered, prava
):
    """P6-04, the spec's own example: Rs1,400 for 15kg, 12kg accepted -> Rs1,120."""
    out = await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    assert out.succeeded
    assert out.charge.amount_minor == 112_000
    assert out.called_prava


async def test_charging_twice_produces_exactly_one_charge(db_session, delivered, prava):
    first = await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    second = await charge_for_delivery(db_session, prava, listing_id=delivered.id)

    assert first.succeeded and second.succeeded
    assert second.already_existed
    assert not second.called_prava, "the second attempt must not touch Prava"

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Charge)
            .where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()
    assert count == 1


async def test_firing_the_same_confirmation_five_times_concurrently_charges_once(
    db_session, delivered, prava
):
    """P6-03 acceptance, verbatim from docs/03-PLAN.md.

    Five workers race. The database decides the winner, not our code — the
    unique constraint on (listing_id, delivery_confirmation_id) is what makes
    this safe, rather than any check-then-act in Python.
    """
    results = await asyncio.gather(
        *[
            charge_for_delivery(db_session, prava, listing_id=delivered.id)
            for _ in range(5)
        ],
        return_exceptions=True,
    )
    ok = [r for r in results if not isinstance(r, Exception)]
    assert ok, f"every attempt failed: {results}"

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Charge)
            .where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()
    assert count == 1, f"expected exactly ONE charge, found {count}"

    # And Prava was asked to move money at most once.
    assert len(prava.charges) == 1


async def test_the_idempotency_key_is_stable_across_attempts(db_session, delivered):
    from app.models import Delivery

    delivery = (
        await db_session.execute(
            select(Delivery).where(Delivery.listing_id == delivered.id)
        )
    ).scalar_one()
    a = idempotency_reference(delivered.id, delivery.id)
    b = idempotency_reference(delivered.id, delivery.id)
    assert a == b, "a per-attempt key would defeat both our unique index and Prava's"


async def test_a_pending_charge_is_resumed_not_abandoned(db_session, delivered, prava):
    """The case docs/01-ARCHITECTURE.md originally got wrong: the row exists but
    the network call never completed. Returning "already charged" here would be
    silent non-payment."""
    await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    charge = (
        await db_session.execute(
            select(Charge).where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()

    # Simulate a worker that died between INSERT and the Prava call.
    charge.status = "pending"
    charge.prava_token_id = None
    await db_session.flush()
    prava.charges.clear()

    out = await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    assert out.called_prava, "a pending charge MUST be retried, not assumed done"
    assert out.succeeded


async def test_a_failed_charge_is_not_silently_retried(db_session, delivered, prava):
    await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    charge = (
        await db_session.execute(
            select(Charge).where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()
    charge.status = "failed"
    charge.failure_reason = "declined"
    await db_session.flush()

    out = await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    assert not out.called_prava
    assert out.charge.status == "failed"


# ==========================================================================
# The cap
# ==========================================================================


async def test_a_charge_over_the_cap_is_refused_and_recorded(
    db_session, redis, seeded, prava
):
    """The mandate cap is a ceiling. We block it locally too — Visa would refuse
    anyway, but there is no reason to spend a network call proving it."""
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    # Authorise only Rs1,000 but let the auction clear at Rs1,400.
    await open_authorisation(
        db_session,
        prava,
        listing_id=listing.id,
        owner_user_id=OWNER,
        owner_email="a@b.c",
        cap_minor=100_000,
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
        outcome=Outcome.ACCEPTED,
        accepted_qty=seeded["qty"],
    )

    out = await charge_for_delivery(db_session, prava, listing_id=listing.id)
    assert not out.succeeded
    assert "exceeds the authorised cap" in out.charge.failure_reason


# ==========================================================================
# P6-05 — reject and timeout create NO charge
# ==========================================================================


async def test_a_rejected_delivery_charges_nothing(db_session, delivered, prava):
    """P6-05 acceptance: no charge row is created."""
    await record_inspection(
        db_session,
        listing_id=delivered.id,
        outcome=Outcome.REJECTED,
        accepted_qty=D("0"),
    )
    with pytest.raises(SettlementError, match="rejected"):
        await charge_for_delivery(db_session, prava, listing_id=delivered.id)

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Charge)
            .where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()
    assert count == 0


async def test_cancelling_an_authorisation_leaves_no_charge(
    db_session, delivered, prava
):
    m = await cancel_authorisation(
        db_session, listing_id=delivered.id, reason="rejected on inspection"
    )
    assert m.status == "cancelled"

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Charge)
            .where(Charge.listing_id == delivered.id)
        )
    ).scalar_one()
    assert count == 0


async def test_charging_without_a_confirmed_delivery_is_refused(
    db_session, redis, seeded, prava
):
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    with pytest.raises(SettlementError, match="no confirmed delivery"):
        await charge_for_delivery(db_session, prava, listing_id=listing.id)


# ==========================================================================
# The ledger — central settlement (R1)
# ==========================================================================


async def test_a_successful_charge_records_every_side_in_the_ledger(
    db_session, delivered, prava, seeded
):
    """Prava cannot pay a seller, so the buyer pays us and we owe the seller.

    ⚠️ THIS TEST CHANGED ON 2 AUG, because the product rule changed: Stockpot
    now keeps a fee. It used to assert exactly two rows, both for the full
    price. That encoded "the seller receives 100%", which is no longer true.

    It now pins down the three things that must hold whatever the fee is:
    the buyer is debited the full winning price, the seller's rows net to
    price minus fee, and the fee is visible as its own line rather than
    hidden inside a reduced credit.
    """
    await charge_for_delivery(db_session, prava, listing_id=delivered.id)

    entries = (
        (
            await db_session.execute(
                select(LedgerEntry).where(LedgerEntry.listing_id == delivered.id)
            )
        )
        .scalars()
        .all()
    )
    split = split_charge(112_000)
    assert split.fee_minor > 0, "this test is meaningless with the fee switched off"

    by_kind = {e.kind: e for e in entries}
    assert set(by_kind) == {"purchase", "sale_payable", "fee"}

    # The buyer pays the price that won the auction, and not a paisa more.
    assert by_kind["purchase"].restaurant_id == seeded["buyer"].id
    assert by_kind["purchase"].direction == "debit"
    assert by_kind["purchase"].amount_minor == 112_000

    # The seller is credited the full price, then charged the fee separately.
    assert by_kind["sale_payable"].restaurant_id == seeded["seller"].id
    assert by_kind["sale_payable"].direction == "credit"
    assert by_kind["sale_payable"].amount_minor == 112_000

    assert by_kind["fee"].restaurant_id == seeded["seller"].id
    assert by_kind["fee"].direction == "debit"
    assert by_kind["fee"].amount_minor == split.fee_minor

    # What the seller actually ends up owed.
    owed = sum(
        e.amount_minor if e.direction == "credit" else -e.amount_minor
        for e in entries
        if e.restaurant_id == seeded["seller"].id
    )
    assert owed == split.net_minor == 112_000 - split.fee_minor


async def test_the_fee_never_falls_on_the_buyer(db_session, delivered, prava, seeded):
    """The buyer's debit equals the charge exactly.

    If the fee were added on top, the mandate cap would stop bounding what the
    buyer actually pays — and docs/00-SPEC.md's best line would become false.
    """
    outcome = await charge_for_delivery(db_session, prava, listing_id=delivered.id)

    buyer_debits = (
        (
            await db_session.execute(
                select(LedgerEntry).where(
                    LedgerEntry.listing_id == delivered.id,
                    LedgerEntry.restaurant_id == seeded["buyer"].id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(buyer_debits) == 1, "the buyer has exactly one line: what they paid"
    assert buyer_debits[0].amount_minor == outcome.charge.amount_minor


async def test_the_mandate_is_marked_consumed_after_a_successful_charge(
    db_session, delivered, prava
):
    await charge_for_delivery(db_session, prava, listing_id=delivered.id)
    m = (
        await db_session.execute(
            select(Mandate).where(Mandate.listing_id == delivered.id)
        )
    ).scalar_one()
    assert m.status == "consumed"
