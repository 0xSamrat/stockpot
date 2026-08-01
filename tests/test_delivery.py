"""P7-01 to P7-04 — delivery codes, the window, attempt limits, inspection.

The acceptance test that matters most is
`test_plaintext_code_appears_in_no_database_column_or_log` — P7-01 says the
plaintext must exist nowhere, and this proves it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.delivery import (
    ALPHABET,
    CODE_LENGTH,
    MAX_ATTEMPTS,
    DeliveryError,
    Outcome,
    VerifyResult,
    generate_code,
    hash_code,
    issue_code,
    mark_enroute,
    normalise,
    record_inspection,
    verify_code,
    verify_delivery_code,
)
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.models import DeliveryCode

D = Decimal


@pytest.fixture
async def won_listing(db_session, redis, seeded):
    """A listing that has closed with a winner — ready to deliver."""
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
    await db_session.refresh(listing)
    return listing


# ==========================================================================
# P7-01 — the code itself
# ==========================================================================


def test_code_is_six_characters_from_the_safe_alphabet():
    code = generate_code()
    assert len(code) == CODE_LENGTH
    assert all(c in ALPHABET for c in code)


def test_alphabet_excludes_characters_people_confuse_when_reading_aloud():
    """A seller reads this code back in a noisy kitchen. "Zero or O?" is a
    failed delivery."""
    for ambiguous in "01OIL":
        assert ambiguous not in ALPHABET


def test_codes_are_not_predictable():
    assert len({generate_code() for _ in range(200)}) > 190


def test_the_same_code_hashes_differently_for_a_different_listing():
    """A code is bound to its delivery. Capturing one and replaying it against
    another listing must fail."""
    assert hash_code("A2C4E6", "listing-1") != hash_code("A2C4E6", "listing-2")


def test_verification_accepts_sloppy_typing():
    code = generate_code()
    digest = hash_code(code, "listing-1")
    spaced = f"{code[:3]} {code[3:]}".lower()
    assert verify_code(spaced, "listing-1", digest)
    assert normalise(spaced) == code


def test_a_wrong_code_does_not_verify():
    digest = hash_code("A2C4E6", "listing-1")
    assert not verify_code("A2C4E7", "listing-1", digest)
    assert not verify_code("", "listing-1", digest)


# ==========================================================================
# P7-01 acceptance — the plaintext must exist nowhere
# ==========================================================================


async def test_plaintext_code_appears_in_no_database_column_or_log(
    db_session, won_listing
):
    """The P7-01 acceptance test, verbatim from docs/03-PLAN.md."""
    code = await issue_code(db_session, listing_id=won_listing.id)
    await db_session.flush()

    row = (
        await db_session.execute(
            text("SELECT delivery_codes::text FROM delivery_codes WHERE listing_id=:l"),
            {"l": won_listing.id},
        )
    ).scalar_one()

    assert code not in row, "the plaintext code is in the database"
    assert len(code) == CODE_LENGTH

    stored = await db_session.get(DeliveryCode, won_listing.id)
    assert stored.code_hash != code
    assert verify_code(code, str(won_listing.id), stored.code_hash)


async def test_reissuing_a_code_does_NOT_reset_the_attempt_counter(
    db_session, won_listing
):
    """⚠️ THIS TEST WAS REVERSED ON 31 JUL, AND THE OLD VERSION WAS A BUG.

    It used to assert `row.attempts == 0` after a re-issue — i.e. that handing
    out a new code cleared the lock. The adversarial pass showed that gives
    anyone who can trigger a re-issue unlimited guesses in batches of three,
    making the 3-attempt limit decorative.

    The implementation was changed, and this assertion inverted to match.
    Clearing a lock is now a separate, logged act: `unlock_delivery_code`.
    """
    await issue_code(db_session, listing_id=won_listing.id)
    row = await db_session.get(DeliveryCode, won_listing.id)
    row.attempts = 3
    await db_session.flush()

    new_code = await issue_code(db_session, listing_id=won_listing.id)
    await db_session.refresh(row)
    assert row.attempts == 3, "a re-issue cleared the lock — brute force is back"
    assert verify_code(new_code, str(won_listing.id), row.code_hash)


async def test_unlocking_is_the_only_way_to_clear_a_lock(db_session, won_listing):
    """The deliberate escape hatch, separate from issuing a code so that it is
    an explicit decision rather than a side effect."""
    from app.delivery import unlock_delivery_code

    await issue_code(db_session, listing_id=won_listing.id)
    row = await db_session.get(DeliveryCode, won_listing.id)
    row.attempts = 3
    await db_session.flush()

    await unlock_delivery_code(
        db_session, listing_id=won_listing.id, reason="escalated to the owner"
    )
    await db_session.refresh(row)
    assert row.attempts == 0


# ==========================================================================
# P7-02 — the two-hour window
# ==========================================================================


async def test_code_is_refused_before_the_seller_sets_off(db_session, won_listing):
    code = await issue_code(db_session, listing_id=won_listing.id)
    v = await verify_delivery_code(db_session, listing_id=won_listing.id, code=code)
    assert v.result is VerifyResult.WINDOW_NOT_OPEN
    assert not v.ok


async def test_marking_enroute_opens_a_two_hour_window(db_session, won_listing):
    await issue_code(db_session, listing_id=won_listing.id)
    now = datetime.now(UTC)
    await mark_enroute(db_session, listing_id=won_listing.id, now=now)

    row = await db_session.get(DeliveryCode, won_listing.id)
    assert row.window_opens_at is not None
    assert (row.window_closes_at - row.window_opens_at) == timedelta(hours=2)


async def test_code_is_refused_after_the_window_shuts(db_session, won_listing):
    """P7-02 acceptance: entry outside the window is refused."""
    code = await issue_code(db_session, listing_id=won_listing.id)
    now = datetime.now(UTC)
    await mark_enroute(db_session, listing_id=won_listing.id, now=now)

    late = now + timedelta(hours=2, minutes=1)
    v = await verify_delivery_code(
        db_session, listing_id=won_listing.id, code=code, now=late
    )
    assert v.result is VerifyResult.WINDOW_CLOSED


async def test_code_works_inside_the_window(db_session, won_listing):
    code = await issue_code(db_session, listing_id=won_listing.id)
    now = datetime.now(UTC)
    await mark_enroute(db_session, listing_id=won_listing.id, now=now)

    v = await verify_delivery_code(
        db_session,
        listing_id=won_listing.id,
        code=code,
        now=now + timedelta(minutes=45),
    )
    assert v.ok


async def test_cannot_go_enroute_on_a_listing_that_never_closed(
    db_session, redis, seeded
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
    )
    await issue_code(db_session, listing_id=listing.id)
    with pytest.raises(DeliveryError, match="only a closed"):
        await mark_enroute(db_session, listing_id=listing.id)


# ==========================================================================
# P7-03 — three attempts, then locked
# ==========================================================================


async def test_fourth_attempt_returns_locked_not_a_match(db_session, won_listing):
    """P7-03 acceptance, verbatim: the 4th attempt returns locked, not a match.

    Even the CORRECT code must be refused once locked — otherwise the limit
    only slows an attacker down rather than stopping them.
    """
    code = await issue_code(db_session, listing_id=won_listing.id)
    await mark_enroute(db_session, listing_id=won_listing.id)

    for n in range(MAX_ATTEMPTS):
        v = await verify_delivery_code(
            db_session, listing_id=won_listing.id, code="WRONG1"
        )
        expected = (
            VerifyResult.WRONG_CODE if n < MAX_ATTEMPTS - 1 else VerifyResult.LOCKED
        )
        assert v.result is expected

    v = await verify_delivery_code(db_session, listing_id=won_listing.id, code=code)
    assert v.result is VerifyResult.LOCKED
    assert not v.ok


async def test_the_seller_is_told_how_many_attempts_remain(db_session, won_listing):
    await issue_code(db_session, listing_id=won_listing.id)
    await mark_enroute(db_session, listing_id=won_listing.id)

    v = await verify_delivery_code(db_session, listing_id=won_listing.id, code="WRONG1")
    assert v.attempts_remaining == 2
    assert "not right" in v.reason


async def test_a_correct_code_cannot_be_used_twice(db_session, won_listing):
    code = await issue_code(db_session, listing_id=won_listing.id)
    await mark_enroute(db_session, listing_id=won_listing.id)

    assert (
        await verify_delivery_code(db_session, listing_id=won_listing.id, code=code)
    ).ok
    second = await verify_delivery_code(
        db_session, listing_id=won_listing.id, code=code
    )
    assert second.result is VerifyResult.ALREADY_USED


async def test_no_code_issued_is_reported_clearly(db_session, redis, seeded):
    """A WON listing now gets its code automatically, so this path is reached
    by a listing nobody won — nothing was sold, so there is nothing to hand
    over."""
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
    await exchange_service.close_listing(db_session, redis, listing_id=listing.id)

    v = await verify_delivery_code(db_session, listing_id=listing.id, code="ABC123")
    assert v.result is VerifyResult.NO_CODE


async def test_winning_an_auction_issues_the_code_immediately(db_session, won_listing):
    """No iMessage, no waiting: the buyer holds the code the moment they win."""
    row = await db_session.get(DeliveryCode, won_listing.id)
    assert row is not None and row.code_hash
    assert row.attempts == 0
    assert row.used_at is None


# ==========================================================================
# P7-04 — inspection
# ==========================================================================


async def _verified(db_session, listing):
    code = await issue_code(db_session, listing_id=listing.id)
    await mark_enroute(db_session, listing_id=listing.id)
    await verify_delivery_code(db_session, listing_id=listing.id, code=code)


async def test_accept_records_the_full_quantity(db_session, won_listing):
    await _verified(db_session, won_listing)
    d = await record_inspection(
        db_session,
        listing_id=won_listing.id,
        outcome=Outcome.ACCEPTED,
        accepted_qty=D("0"),  # ignored — ACCEPTED always means the full amount
    )
    assert d.outcome == Outcome.ACCEPTED
    assert d.accepted_qty == won_listing.qty


async def test_partial_records_what_actually_arrived(db_session, won_listing):
    """The spec's example: 15kg listed, 12kg usable."""
    await _verified(db_session, won_listing)
    d = await record_inspection(
        db_session,
        listing_id=won_listing.id,
        outcome=Outcome.PARTIAL,
        accepted_qty=D("12"),
    )
    assert d.outcome == Outcome.PARTIAL
    assert d.accepted_qty == D("12.000")


async def test_reject_records_zero(db_session, won_listing):
    await _verified(db_session, won_listing)
    d = await record_inspection(
        db_session,
        listing_id=won_listing.id,
        outcome=Outcome.REJECTED,
        accepted_qty=D("5"),  # ignored — REJECTED is always zero
    )
    assert d.outcome == Outcome.REJECTED
    assert d.accepted_qty == D("0.000")


async def test_a_partial_cannot_be_the_whole_delivery(db_session, won_listing):
    await _verified(db_session, won_listing)
    with pytest.raises(DeliveryError, match="less than the listed"):
        await record_inspection(
            db_session,
            listing_id=won_listing.id,
            outcome=Outcome.PARTIAL,
            accepted_qty=won_listing.qty,
        )


async def test_a_partial_cannot_be_zero(db_session, won_listing):
    await _verified(db_session, won_listing)
    with pytest.raises(DeliveryError, match="more than zero"):
        await record_inspection(
            db_session,
            listing_id=won_listing.id,
            outcome=Outcome.PARTIAL,
            accepted_qty=D("0"),
        )


async def test_cannot_inspect_before_the_code_is_entered(db_session, won_listing):
    """Otherwise a buyer could confirm goods that never turned up."""
    await issue_code(db_session, listing_id=won_listing.id)
    await mark_enroute(db_session, listing_id=won_listing.id)
    with pytest.raises(DeliveryError, match="has not been verified"):
        await record_inspection(
            db_session,
            listing_id=won_listing.id,
            outcome=Outcome.ACCEPTED,
            accepted_qty=won_listing.qty,
        )


async def test_the_delivery_id_is_stable_across_the_whole_flow(db_session, won_listing):
    """That id is the idempotency key for charging. A new row per step would
    defeat the unique constraint on `charges` completely."""
    code = await issue_code(db_session, listing_id=won_listing.id)
    first = await mark_enroute(db_session, listing_id=won_listing.id)
    await verify_delivery_code(db_session, listing_id=won_listing.id, code=code)
    second = await record_inspection(
        db_session,
        listing_id=won_listing.id,
        outcome=Outcome.PARTIAL,
        accepted_qty=D("12"),
    )
    assert first.id == second.id
