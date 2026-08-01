"""P7-02/03/04 — the delivery window, code entry, and inspection.

The sequence, and who does what:

    bid won         buyer is sent a 6-character code over iMessage
    seller sets off seller marks "en route", opening a 2-hour window
    seller arrives  seller ASKS THE BUYER for the code and enters it
    code accepted   the buyer is prompted to inspect the goods
    inspection      accept / partial / reject  ->  charge, part-charge, or none

The seller types the code, not the buyer. That is the point: only someone
physically standing in front of the buyer can learn it. A buyer-entered code
would prove nothing.

Entering the code does NOT move money. It opens the inspection. Money moves on
what the buyer says arrived.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.codes import MAX_ATTEMPTS, generate_code, hash_code, verify_code
from app.exchange.state import ListingStatus
from app.models import Delivery, DeliveryCode, Listing

log = structlog.get_logger("app.delivery")

WINDOW_HOURS = 2


class Outcome(StrEnum):
    ACCEPTED = "accepted"
    PARTIAL = "partial"
    REJECTED = "rejected"
    TIMEOUT = "timeout"


class VerifyResult(StrEnum):
    OK = "ok"
    WRONG_CODE = "wrong_code"
    LOCKED = "locked"
    WINDOW_NOT_OPEN = "window_not_open"
    WINDOW_CLOSED = "window_closed"
    ALREADY_USED = "already_used"
    NO_CODE = "no_code"


REASONS: dict[VerifyResult, str] = {
    VerifyResult.OK: "code accepted — please inspect the delivery",
    VerifyResult.WRONG_CODE: "that code is not right",
    VerifyResult.LOCKED: "too many wrong attempts — this delivery is locked",
    VerifyResult.WINDOW_NOT_OPEN: "the seller has not marked this as en route yet",
    VerifyResult.WINDOW_CLOSED: "the delivery window has closed",
    VerifyResult.ALREADY_USED: "this code has already been used",
    VerifyResult.NO_CODE: "no delivery code has been issued for this listing",
}


@dataclass(frozen=True, slots=True)
class Verification:
    result: VerifyResult
    attempts_remaining: int = 0

    @property
    def ok(self) -> bool:
        return self.result is VerifyResult.OK

    @property
    def reason(self) -> str:
        return REASONS[self.result]


class DeliveryError(Exception):
    pass


async def issue_code(session: AsyncSession, *, listing_id: uuid.UUID) -> str:
    """Create the code for a won listing and return the PLAINTEXT — once.

    This is the only moment the plaintext exists. It goes straight into the
    iMessage to the buyer and is never stored, never logged, never returned
    again. Only the keyed digest is persisted.

    Re-issuing replaces the code, which also resets the attempt counter — the
    escape hatch if a demo gets stuck with a locked delivery.
    """
    code = generate_code()
    digest = hash_code(code, str(listing_id))

    existing = await session.get(DeliveryCode, listing_id)
    if existing is None:
        session.add(DeliveryCode(listing_id=listing_id, code_hash=digest, attempts=0))
    else:
        # SECURITY (adversarial finding C1, 31 Jul): re-issuing used to reset
        # `attempts` to 0. Anyone able to trigger a re-issue then had unlimited
        # guesses in batches of three — the lock was decorative.
        # The counter now SURVIVES a re-issue. Clearing a lock is a separate,
        # deliberate, audited act: see `unlock_delivery_code`.
        existing.code_hash = digest
        existing.used_at = None
    await session.flush()

    # Note what was issued, NEVER what it was.
    log.info("delivery.code_issued", listing_id=str(listing_id))
    return code


async def unlock_delivery_code(
    session: AsyncSession, *, listing_id: uuid.UUID, reason: str
) -> DeliveryCode | None:
    """Clear a lock after escalation. The ONLY way to reset the attempt count.

    Deliberately separate from `issue_code` so that unlocking is an explicit,
    logged decision rather than a side effect of handing out a new code. See
    adversarial finding C1.
    """
    row = await session.get(DeliveryCode, listing_id)
    if row is None:
        return None
    row.attempts = 0
    await session.flush()
    log.warning("delivery.code_unlocked", listing_id=str(listing_id), reason=reason)
    return row


async def mark_enroute(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    now: datetime | None = None,
    window_hours: int = WINDOW_HOURS,
) -> Delivery:
    """Seller sets off. Opens the window in which the code will be accepted."""
    now = now or datetime.now(UTC)

    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise DeliveryError(f"no listing {listing_id}")
    if ListingStatus(listing.status) is not ListingStatus.CLOSED:
        raise DeliveryError(
            f"listing {listing_id} is {listing.status}; only a closed (won) "
            "listing can be delivered"
        )

    code_row = await session.get(DeliveryCode, listing_id)
    if code_row is None:
        raise DeliveryError(
            f"no delivery code issued for {listing_id} — call issue_code first"
        )

    # SECURITY (adversarial finding C2, 31 Jul): calling this again used to
    # push the window forward, so a seller could keep a delivery open forever
    # and the timeout protecting the buyer would never fire. The window is set
    # ONCE, by the first departure.
    if code_row.window_opens_at is None:
        code_row.window_opens_at = now
        code_row.window_closes_at = now + timedelta(hours=window_hours)
    closes_at = code_row.window_closes_at

    delivery = await _get_or_create_delivery(session, listing_id)
    delivery.enroute_at = now
    await session.flush()

    log.info(
        "delivery.enroute",
        listing_id=str(listing_id),
        window_closes_at=closes_at.isoformat(),
    )
    return delivery


async def verify_delivery_code(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    code: str,
    now: datetime | None = None,
) -> Verification:
    """The seller enters the code on arrival.

    Max 3 attempts, then locked — the 4th is not even compared. Every failure
    path returns a typed result rather than raising, because the seller is
    standing in a kitchen and needs to be told what went wrong.
    """
    now = now or datetime.now(UTC)

    row = await session.get(DeliveryCode, listing_id, with_for_update=True)
    if row is None:
        return Verification(VerifyResult.NO_CODE)

    if row.used_at is not None:
        return Verification(VerifyResult.ALREADY_USED)

    # Lock check FIRST. A locked delivery must not leak whether a guess was
    # right, and must not let an attacker keep probing.
    if row.attempts >= MAX_ATTEMPTS:
        log.warning("delivery.code_locked", listing_id=str(listing_id))
        return Verification(VerifyResult.LOCKED)

    if row.window_opens_at is None:
        return Verification(VerifyResult.WINDOW_NOT_OPEN, MAX_ATTEMPTS - row.attempts)
    if row.window_closes_at is not None and now > row.window_closes_at:
        return Verification(VerifyResult.WINDOW_CLOSED)

    if not verify_code(code, str(listing_id), row.code_hash):
        row.attempts += 1
        await session.flush()
        remaining = MAX_ATTEMPTS - row.attempts
        log.warning(
            "delivery.code_wrong",
            listing_id=str(listing_id),
            attempts=row.attempts,
            remaining=remaining,
        )
        if remaining <= 0:
            # Escalation hook: this is where P8 notifies the owner.
            log.warning("delivery.code_escalated", listing_id=str(listing_id))
            return Verification(VerifyResult.LOCKED)
        return Verification(VerifyResult.WRONG_CODE, remaining)

    row.used_at = now
    await session.flush()
    log.info("delivery.code_accepted", listing_id=str(listing_id))
    return Verification(VerifyResult.OK, MAX_ATTEMPTS - row.attempts)


async def record_inspection(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    outcome: Outcome,
    accepted_qty: Decimal,
    now: datetime | None = None,
) -> Delivery:
    """The buyer says what actually turned up. This decides what is charged.

    The code must already have been accepted — inspecting a delivery nobody
    verified would let a buyer confirm goods that never arrived.

    Quantity rules, enforced here rather than trusted from the caller:
      accepted -> the full listed quantity
      partial  -> more than zero, less than the full quantity
      rejected -> zero
    """
    now = now or datetime.now(UTC)

    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise DeliveryError(f"no listing {listing_id}")

    code_row = await session.get(DeliveryCode, listing_id)
    if code_row is None or code_row.used_at is None:
        raise DeliveryError(
            f"delivery code for {listing_id} has not been verified — the "
            "seller must enter it before the buyer can inspect"
        )

    if outcome is Outcome.REJECTED:
        accepted_qty = Decimal(0)
    elif outcome is Outcome.ACCEPTED:
        accepted_qty = listing.qty
    else:
        if accepted_qty <= 0:
            raise DeliveryError("a partial acceptance must be more than zero")
        if accepted_qty >= listing.qty:
            raise DeliveryError(
                "a partial acceptance must be less than the listed quantity — "
                "use ACCEPTED for a full delivery"
            )

    delivery = await _get_or_create_delivery(session, listing_id)
    delivery.confirmed_at = now
    delivery.accepted_qty = accepted_qty
    delivery.outcome = str(outcome)
    await session.flush()

    log.info(
        "delivery.inspected",
        listing_id=str(listing_id),
        outcome=str(outcome),
        accepted_qty=str(accepted_qty),
        listed_qty=str(listing.qty),
    )
    return delivery


async def _get_or_create_delivery(
    session: AsyncSession, listing_id: uuid.UUID
) -> Delivery:
    """One delivery row per listing.

    Its `id` is the `delivery_confirmation_id` that keys idempotent charging,
    so it MUST be stable across retries. Creating a second row per attempt
    would defeat the idempotency key on `charges` entirely.
    """
    from sqlalchemy import select

    existing = (
        await session.execute(select(Delivery).where(Delivery.listing_id == listing_id))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    delivery = Delivery(listing_id=listing_id)
    session.add(delivery)
    await session.flush()
    return delivery
