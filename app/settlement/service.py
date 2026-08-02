"""P6-02 to P6-05 — settlement. Where money actually moves.

This joins the two halves: the delivery code knows food arrived, the Prava
client knows how to charge a card. Nothing else in the project matters as much
as the idempotency here, and CLAUDE.md rule 5 says so explicitly: "this is the
one thing judges will probe."

THE CHARGE PROTOCOL (P6-03), in order, and the order is the whole point:

    1. INSERT the charge row with status='pending' INSIDE the transaction,
       BEFORE any network call.
    2. On unique conflict, read the existing row and BRANCH ON ITS STATUS:
         succeeded -> return it. Do not call Prava.
         failed    -> return it. Do not silently retry a refusal.
         pending   -> a previous attempt died mid-flight. Retry Prava with the
                      SAME reference, so their side deduplicates too.
    3. Only then call Prava.
    4. Record the outcome.

`docs/01-ARCHITECTURE.md` originally said "if it conflicts, the charge already
happened — return the existing one." That is WRONG when the Prava call timed
out after the row was inserted: the row exists, no money moved, and every
retry reports success. Silent non-payment on the one path that must be right.

SETTLEMENT IS CENTRAL (R1). Prava is not peer-to-peer, so the buyer pays us and
the seller's share is recorded as a payable in `ledger_entries`. Say that
plainly; do not imply restaurants pay each other directly.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.prava.base import Merchant, PravaClient, PravaError, Product
from app.clients.prava.client import minor_to_decimal_string
from app.config import get_settings
from app.delivery.service import Outcome
from app.exchange.clearing import settlement_amount_minor
from app.exchange.state import ListingStatus
from app.models import (
    Bid,
    Charge,
    Delivery,
    LedgerEntry,
    Listing,
    Mandate,
    Restaurant,
)
from app.settlement.fees import split_charge

log = structlog.get_logger("app.settlement")

MANDATE_VALID_DAYS = 7

# How many separate charges one approval allows.
#
# ⚠️ Prava DEFAULTS THIS TO 1. Leave it unset and a "budget" mandate buys
# exactly one trade — which is almost certainly why their own support told us
# multi-charge mandates were not live.
#
# Probed 31 Jul: session creation accepts 10, 50, 100, 1000 and 10000 without
# complaint, so there is no low ceiling to design around. Set high on purpose:
# the REAL limit is the money. A ₹8,000 budget spent in ~₹1,000 trades runs out
# after 8 charges regardless of this number, and the cap is enforced by Visa.
#
# HONESTY NOTE: only TWO successive charges have been proven end to end
# (₹1,120 then ₹200 against a ₹1,400 budget). Everything above that is
# accepted-but-unverified.
MANDATE_MAX_CHARGES = 1000
PLATFORM_MERCHANT = Merchant(
    name="Stockpot",
    url="https://prava.space",
    country_code_iso2="IN",
    category_code="5499",
)


class SettlementError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ChargeOutcome:
    charge: Charge
    already_existed: bool
    called_prava: bool

    @property
    def succeeded(self) -> bool:
        return self.charge.status == "succeeded"


def idempotency_reference(listing_id: uuid.UUID, delivery_id: uuid.UUID) -> str:
    """The key, on both sides.

    Derived from (listing, delivery) rather than generated per attempt — a
    fresh id per retry would defeat the unique constraint on `charges` AND
    Prava's own deduplication in one go.
    """
    return f"stockpot:{listing_id}:{delivery_id}"


# ==========================================================================
# P6-02 — the authorisation
# ==========================================================================


async def open_authorisation(
    session: AsyncSession,
    prava: PravaClient,
    *,
    listing_id: uuid.UUID,
    owner_user_id: str,
    owner_email: str,
    cap_minor: int,
    currency: str,
) -> tuple[Mandate, str]:
    """Ask the owner to authorise a ceiling. Returns the row and the URL they
    open to approve it with a passkey.

    Called when a SHORTAGE is POSTED, capped at the walk-away price — NOT after
    a bid wins. That ordering is the whole reason the cap is enforced by Visa
    rather than by our own code, which is Beat 3 of the demo.

    Uses `create_mandate`, not `create_session`. A plain session is a one-off
    purchase whose amount is consumed by the purchase itself; a later charge
    then fails with the amounts added together. See the note in
    `app/clients/prava/client.py`.
    """
    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise SettlementError(f"no listing {listing_id}")

    prava_session = await prava.create_mandate(
        user_id=owner_user_id,
        user_email=owner_email,
        cap_minor=cap_minor,
        currency=currency,
        description=f"Stockpot trade authorisation ({listing.qty}{listing.unit})",
        merchant=PLATFORM_MERCHANT,
        products=[
            Product(
                description=f"Ingredient trade up to "
                f"{minor_to_decimal_string(cap_minor)} {currency}",
                unit_price=Decimal(minor_to_decimal_string(cap_minor)),
            )
        ],
        max_charges=MANDATE_MAX_CHARGES,
        valid_until=datetime.now(UTC) + timedelta(days=MANDATE_VALID_DAYS),
    )

    stmt = (
        pg_insert(Mandate)
        .values(
            listing_id=listing_id,
            cap_minor=cap_minor,
            currency=currency,
            status="pending",
            expires_at=datetime.now(UTC) + timedelta(days=MANDATE_VALID_DAYS),
        )
        .on_conflict_do_update(
            index_elements=[Mandate.listing_id],
            set_={"cap_minor": cap_minor, "status": "pending"},
        )
        .returning(Mandate)
    )
    mandate = (await session.execute(stmt)).scalar_one()
    await session.flush()

    log.info(
        "settlement.authorisation_opened",
        listing_id=str(listing_id),
        cap_minor=cap_minor,
        prava_session=prava_session.session_id,
    )
    return mandate, prava_session.iframe_url


async def open_standing_authorisation(
    prava: PravaClient,
    *,
    restaurant: Restaurant,
    cap_minor: int,
    currency: str,
) -> str:
    """Authorise a card BEFORE any trade exists. Returns the approve URL.

    ⚠️ THE USER ID IS THE ENTIRE MECHANISM. `f"stockpot-{restaurant.id}"` is
    the same string `app/api/fulfilment.py` builds when a trade needs paying,
    and `find_mandate_for_user` looks mandates up by exactly that. So one set
    up here is found and bound automatically at trade time — with nothing
    stored on our side and no change whatsoever to how charges work.

    ⚠️ IT WRITES NO ROW, DELIBERATELY. `mandates` is per-listing by design:
    `UNIQUE(listing_id)`, `NOT NULL`. Loosening either on the money path, to
    duplicate something Prava already holds, would be real risk for no gain.

    ⚠️ AND IT IS A HEAD START, NOT A GUARANTEE. Found 31 Jul by charging a
    real mandate: the mandate lasts 7 days, but a charge attempted about two
    hours after the passkey came back "expired authorization". That is a
    LOWER BOUND on the decay, not a measured lifetime — it was already dead by
    then, and Prava publishes no figure. When it lapses `state` stops being
    "available", `find_mandate_for_user` returns None, and the trade path
    opens a fresh authorisation exactly as it does today. Nothing breaks —
    but the screen must say so rather than showing a tick that quietly
    stopped meaning anything. See docs/05-RISKS.md.
    """
    prava_session = await prava.create_mandate(
        user_id=f"stockpot-{restaurant.id}",
        user_email=restaurant.owner_email or get_settings().owner_email or "",
        cap_minor=cap_minor,
        currency=currency,
        description=f"Stockpot ingredient trades for {restaurant.name}",
        merchant=PLATFORM_MERCHANT,
        products=[
            Product(
                description=(
                    f"Ingredient trades up to "
                    f"{minor_to_decimal_string(cap_minor)} {currency}"
                ),
                unit_price=Decimal(minor_to_decimal_string(cap_minor)),
            )
        ],
        max_charges=MANDATE_MAX_CHARGES,
        valid_until=datetime.now(UTC) + timedelta(days=MANDATE_VALID_DAYS),
    )

    log.info(
        "settlement.standing_authorisation_opened",
        restaurant_id=str(restaurant.id),
        cap_minor=cap_minor,
        prava_session=prava_session.session_id,
    )
    return prava_session.iframe_url


async def bind_mandate(
    session: AsyncSession,
    prava: PravaClient,
    *,
    listing_id: uuid.UUID,
    owner_user_id: str,
) -> Mandate:
    """After the owner approves, attach the real Prava mandate to our row."""
    mandate = (
        await session.execute(select(Mandate).where(Mandate.listing_id == listing_id))
    ).scalar_one_or_none()
    if mandate is None:
        raise SettlementError(f"no authorisation opened for listing {listing_id}")

    found = await prava.find_mandate_for_user(owner_user_id)
    if found is None:
        raise SettlementError(
            f"no chargeable mandate for {owner_user_id} — has the owner "
            "completed the passkey?"
        )

    mandate.prava_mandate_id = found.mandate_id
    mandate.status = "active"
    await session.flush()
    log.info(
        "settlement.mandate_bound",
        listing_id=str(listing_id),
        prava_mandate_id=found.mandate_id,
        cap_minor=found.approved_amount_minor,
    )
    return mandate


# ==========================================================================
# P6-03 / P6-04 — the idempotent charge
# ==========================================================================


async def charge_for_delivery(
    session: AsyncSession,
    prava: PravaClient,
    *,
    listing_id: uuid.UUID,
) -> ChargeOutcome:
    """Charge the buyer for what actually arrived. Safe to call any number of
    times, from any number of workers, concurrently.

    P6-04: the winning price covers the full listed quantity, so 12kg of 15kg
    pays 12/15ths. Rounded down, so rounding can only favour the buyer, and it
    can never exceed the winning price — which is what keeps it under the cap.
    """
    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise SettlementError(f"no listing {listing_id}")

    delivery = (
        await session.execute(select(Delivery).where(Delivery.listing_id == listing_id))
    ).scalar_one_or_none()
    if delivery is None or delivery.confirmed_at is None:
        raise SettlementError(
            f"listing {listing_id} has no confirmed delivery — nothing to charge"
        )

    if delivery.outcome == Outcome.REJECTED:
        raise SettlementError(
            "delivery was rejected — there is nothing to charge. "
            "Call cancel_authorisation instead."
        )

    winner = (
        await session.get(Bid, listing.winner_bid_id) if listing.winner_bid_id else None
    )
    if winner is None:
        raise SettlementError(f"listing {listing_id} has no winning bid")

    amount_minor = settlement_amount_minor(
        winner.price_minor, listing.qty, delivery.accepted_qty or 0
    )
    if amount_minor <= 0:
        raise SettlementError("nothing was accepted — no charge to make")

    # ---- STEP 0: validate BEFORE claiming anything -----------------------
    # State problems are raised, not recorded. The claim below exists to win a
    # race between concurrent workers — not to discover that this trade was
    # never chargeable. Claiming first left `failed` rows behind for deliveries
    # that never had a valid authorisation (adversarial finding A1).
    mandate = (
        await session.execute(select(Mandate).where(Mandate.listing_id == listing_id))
    ).scalar_one_or_none()
    if mandate is None or not mandate.prava_mandate_id:
        raise SettlementError(f"listing {listing_id} has no bound mandate")

    # A cancelled mandate still carries its prava_mandate_id, so checking only
    # "is it bound?" let a buyer who REJECTED a delivery be charged anyway.
    #
    # Note what is NOT blocked here: "consumed". A consumed mandate means a
    # charge already succeeded, and the unique key on
    # (listing_id, delivery_confirmation_id) already stops a second one. An
    # earlier, broader version of this check blocked "consumed" too — and
    # thereby broke idempotent REPLAY, turning "return the original charge"
    # into an exception. Block only what is genuinely un-chargeable.
    if mandate.status in ("cancelled", "expired"):
        raise SettlementError(
            f"mandate for listing {listing_id} is {mandate.status} — refusing "
            "to charge a cancelled authorisation"
        )

    reference = idempotency_reference(listing_id, delivery.id)

    # ---- STEP 1: claim the charge in the database BEFORE any network call ----
    existing = await _claim_charge(
        session,
        listing_id=listing_id,
        delivery_id=delivery.id,
        amount_minor=amount_minor,
        currency=listing.currency,
        reference=reference,
    )
    charge, was_new = existing

    # ---- STEP 2: branch on the EXISTING status, not on mere existence ----
    if not was_new:
        if charge.status == "succeeded":
            log.info("settlement.charge_deduplicated", listing_id=str(listing_id))
            return ChargeOutcome(charge, already_existed=True, called_prava=False)
        if charge.status == "failed":
            log.info("settlement.charge_already_failed", listing_id=str(listing_id))
            return ChargeOutcome(charge, already_existed=True, called_prava=False)
        # status == "pending": a previous attempt died mid-flight. Fall through
        # and retry with the SAME reference so Prava deduplicates its side.
        log.warning(
            "settlement.resuming_pending_charge",
            listing_id=str(listing_id),
            reference=reference,
        )

    # A money refusal IS recorded — an over-cap attempt is worth an audit row,
    # unlike a state error which never should have been attempted at all.
    if amount_minor > mandate.cap_minor:
        # Our own guard. Visa would refuse this anyway — that refusal is the
        # demo — but there is no reason to spend a network call proving it.
        charge.status = "failed"
        charge.failure_reason = (
            f"amount {amount_minor} exceeds the authorised cap {mandate.cap_minor}"
        )
        await session.flush()
        log.warning("settlement.over_cap_blocked_locally", listing_id=str(listing_id))
        return ChargeOutcome(charge, already_existed=not was_new, called_prava=False)

    # ---- STEP 3: now, and only now, move money ----
    try:
        result = await prava.charge_mandate(
            mandate.prava_mandate_id,
            amount_minor=amount_minor,
            currency=listing.currency,
            reference=reference,
        )
    except PravaError as exc:
        # Leave the row PENDING. A later retry resumes it rather than treating
        # a transport failure as a decision.
        log.exception("settlement.charge_errored", listing_id=str(listing_id))
        raise SettlementError(f"charge failed: {exc}") from exc

    # ---- STEP 4: record what happened ----
    if result.error_code or result.status == "failed":
        charge.status = "failed"
        charge.failure_reason = f"{result.error_code}: {result.error_message}"
        await session.flush()
        log.warning(
            "settlement.charge_declined",
            listing_id=str(listing_id),
            code=result.error_code,
            over_cap=result.over_cap,
        )
        return ChargeOutcome(charge, already_existed=not was_new, called_prava=True)

    charge.status = "succeeded"
    charge.prava_token_id = result.credential.token if result.credential else None
    mandate.status = "consumed"

    # The listing is finished. `settled` is the terminal state the lifecycle in
    # app/exchange/state.py has always documented, and until now nothing ever
    # performed the transition — every paid trade sat on `closed` forever, so
    # nothing downstream could tell a paid trade from an unpaid one.
    #
    # Guarded, not asserted: an EXPIRED or CANCELLED listing should never reach
    # here, and if one somehow does, a paid charge must not be lost to a state
    # error. The charge is the record of truth; the status is a label on it.
    if ListingStatus(listing.status) is ListingStatus.CLOSED:
        listing.status = str(ListingStatus.SETTLED)
    else:
        log.warning(
            "settlement.not_marking_settled",
            listing_id=str(listing_id),
            status=listing.status,
        )
    await session.flush()

    await _record_ledger(
        session,
        listing=listing,
        winner=winner,
        amount_minor=amount_minor,
    )

    log.info(
        "settlement.charged",
        listing_id=str(listing_id),
        amount_minor=amount_minor,
        currency=listing.currency,
        outcome=delivery.outcome,
    )
    return ChargeOutcome(charge, already_existed=not was_new, called_prava=True)


async def _claim_charge(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    delivery_id: uuid.UUID,
    amount_minor: int,
    currency: str,
    reference: str,
) -> tuple[Charge, bool]:
    """Insert the pending charge, or return the one already there.

    The database decides the winner of a race, not our code. Two workers doing
    this at the same instant produce exactly one row.
    """
    stmt = (
        pg_insert(Charge)
        .values(
            listing_id=listing_id,
            delivery_confirmation_id=delivery_id,
            amount_minor=amount_minor,
            currency=currency,
            prava_idempotency_key=reference,
            status="pending",
        )
        .on_conflict_do_nothing(
            index_elements=[Charge.listing_id, Charge.delivery_confirmation_id]
        )
        .returning(Charge)
    )
    inserted = (await session.execute(stmt)).scalar_one_or_none()
    if inserted is not None:
        await session.flush()
        return inserted, True

    existing = (
        await session.execute(
            select(Charge).where(
                Charge.listing_id == listing_id,
                Charge.delivery_confirmation_id == delivery_id,
            )
        )
    ).scalar_one()
    return existing, False


async def _record_ledger(
    session: AsyncSession,
    *,
    listing: Listing,
    winner: Bid,
    amount_minor: int,
) -> None:
    """Central settlement (R1): the buyer paid us, and we owe the seller.

    Prava cannot pay a third party — every outbound route 404s exactly like a
    nonsense control path, probed 2 Aug. So no money reaches the seller
    directly. What we owe them is recorded here, and `app/settlement/payouts.py`
    is what eventually sends it.

    Three rows, not two:

        buyer   debit   the winning price          purchase
        seller  credit  the winning price          sale_payable
        seller  debit   Stockpot's cut             fee

    ⚠️ THE FEE IS ITS OWN ROW ON PURPOSE. Crediting the seller a quietly
    reduced amount would net out to the same number while hiding what was
    taken. A seller can point at this row and ask about it, which is the
    whole reason the ledger exists.

    ⚠️ THE BUYER'S DEBIT IS THE FULL PRICE. The fee comes off the seller and is
    never added on top, or the mandate cap would stop bounding what the buyer
    actually pays — and that claim is the best line in the pitch.
    """
    buyer_id, seller_id = (
        (winner.restaurant_id, listing.restaurant_id)
        if listing.kind == "SURPLUS"
        else (listing.restaurant_id, winner.restaurant_id)
    )
    split = split_charge(amount_minor)

    entries = [
        LedgerEntry(
            restaurant_id=buyer_id,
            listing_id=listing.id,
            direction="debit",
            amount_minor=split.gross_minor,
            currency=listing.currency,
            kind="purchase",
            memo="paid to Stockpot on delivery confirmation",
        ),
        LedgerEntry(
            restaurant_id=seller_id,
            listing_id=listing.id,
            direction="credit",
            amount_minor=split.gross_minor,
            currency=listing.currency,
            kind="sale_payable",
            memo="owed by Stockpot for this delivery",
        ),
    ]

    # A zero fee writes no row at all. `amount_minor > 0` is a CHECK
    # constraint, and a ₹0.00 line on a statement is noise either way.
    if split.fee_minor > 0:
        entries.append(
            LedgerEntry(
                restaurant_id=seller_id,
                listing_id=listing.id,
                direction="debit",
                amount_minor=split.fee_minor,
                currency=listing.currency,
                kind="fee",
                memo=f"Stockpot fee, {split.fee_percent} of this sale",
            )
        )

    session.add_all(entries)
    await session.flush()

    log.info(
        "settlement.ledger_recorded",
        listing_id=str(listing.id),
        gross_minor=split.gross_minor,
        fee_minor=split.fee_minor,
        net_to_seller_minor=split.net_minor,
    )


# ==========================================================================
# P6-05 — reject and timeout
# ==========================================================================


async def cancel_authorisation(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    reason: str,
) -> Mandate | None:
    """Rejected or timed out: cancel the mandate and charge nothing.

    P6-05 acceptance: no charge row is created. Nothing here touches `charges`.
    """
    mandate = (
        await session.execute(select(Mandate).where(Mandate.listing_id == listing_id))
    ).scalar_one_or_none()
    if mandate is None:
        return None

    mandate.status = "cancelled"
    await session.flush()
    log.info(
        "settlement.authorisation_cancelled",
        listing_id=str(listing_id),
        reason=reason,
    )
    return mandate
