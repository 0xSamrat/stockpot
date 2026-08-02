"""Getting a seller their money.

The charge path records what Stockpot owes a seller. This is what clears it.

⚠️ HOW THE SAME MONEY IS STOPPED FROM BEING PAID TWICE.

Not by a running total, and not by a check-then-act in Python. Every payable
line is a `ledger_entries` row, and a payout CLAIMS rows by stamping its own id
onto them:

    UPDATE ledger_entries SET payout_id = :new
    WHERE restaurant_id = :r AND payout_id IS NULL AND kind IN (...)

A row holds one payout id. Two requests racing hit the same rows, Postgres
serialises them, and the second finds nothing left to claim. "Still owed" is
then just the unclaimed rows — there is no separate balance that could drift
out of step with the entries, because there is no separate balance.

That is also why the amount is computed FROM the claimed rows rather than
being read first and trusted: whatever a request actually claimed is exactly
what it pays.

⚠️ A FAILED PAYOUT RELEASES ITS ROWS. Otherwise a bank rejection would leave
the money marked as settled and the seller would simply never be paid again —
a silent loss, which is the worst shape a money bug can take.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.payouts import (
    Destination,
    PayoutRail,
    PayoutRailError,
    PayoutRequest,
)
from app.config import get_settings
from app.models import LedgerEntry, Payout, PayoutAccount, Restaurant
from app.models.settlement import PAYABLE_KINDS
from app.security import decrypt, encrypt

log = structlog.get_logger("app.settlement.payouts")


class PayoutError(RuntimeError):
    """Something about this payout request does not make sense."""


class NoPayoutAccount(PayoutError):
    """Nowhere to send the money. Asked for by name so the API can say so."""


# ==========================================================================
# Where the money goes
# ==========================================================================


def _mask(method: str, account: str) -> str:
    """What screens and logs are allowed to see.

    A bank account shows its last four digits, the way a card does. A UPI id
    keeps its provider — `sam@okhdfc` becomes `sa••••@okhdfc` — because the
    provider is how someone recognises their own handle, and it is not secret.
    """
    account = account.strip()
    if method == "upi" and "@" in account:
        local, _, domain = account.partition("@")
        head = local[:2] if len(local) > 3 else local[:1]
        return f"{head}••••@{domain}"
    tail = account[-4:] if len(account) >= 4 else account
    return f"••••{tail}"


async def set_payout_account(
    session: AsyncSession,
    *,
    restaurant_id: uuid.UUID,
    method: str,
    account_name: str,
    account: str,
    ifsc: str | None = None,
) -> PayoutAccount:
    """Save where a kitchen wants its money sent, encrypting the account.

    ⚠️ NOT VERIFIED AGAINST THE BANK, and the screen says so. We have no rail
    that could verify it. A green tick on an unverified account number is
    exactly the sort of reassurance that turns into a misdirected transfer.
    """
    if method not in {"bank", "upi"}:
        raise PayoutError(f"method must be 'bank' or 'upi', got {method!r}")
    account = account.strip()
    account_name = account_name.strip()
    if not account:
        raise PayoutError("an account number or UPI id is required")
    if not account_name:
        raise PayoutError("the name on the account is required")
    if method == "bank" and not (ifsc or "").strip():
        raise PayoutError("a bank transfer needs an IFSC code")
    if method == "upi" and "@" not in account:
        raise PayoutError("a UPI id looks like name@bank")

    existing = (
        await session.execute(
            select(PayoutAccount).where(PayoutAccount.restaurant_id == restaurant_id)
        )
    ).scalar_one_or_none()

    masked = _mask(method, account)
    now = datetime.now(UTC)

    if existing is None:
        row = PayoutAccount(
            restaurant_id=restaurant_id,
            method=method,
            account_name=account_name,
            details_enc=encrypt(account),
            ifsc=(ifsc or "").strip().upper() or None,
            masked=masked,
            updated_at=now,
        )
        session.add(row)
    else:
        existing.method = method
        existing.account_name = account_name
        existing.details_enc = encrypt(account)
        existing.ifsc = (ifsc or "").strip().upper() or None
        existing.masked = masked
        existing.updated_at = now
        row = existing

    await session.flush()
    # Masked only. The account number must not reach a log line.
    log.info(
        "payout.account_saved",
        restaurant_id=str(restaurant_id),
        method=method,
        destination=masked,
    )
    return row


async def get_payout_account(
    session: AsyncSession, *, restaurant_id: uuid.UUID
) -> PayoutAccount | None:
    return (
        await session.execute(
            select(PayoutAccount).where(PayoutAccount.restaurant_id == restaurant_id)
        )
    ).scalar_one_or_none()


def _destination(account: PayoutAccount) -> Destination:
    """Decrypt, for the rail only. Never for a response."""
    return Destination(
        method=account.method,  # type: ignore[arg-type]
        name=account.account_name,
        account=decrypt(account.details_enc),
        masked=account.masked,
        ifsc=account.ifsc,
    )


# ==========================================================================
# What is owed
# ==========================================================================

#: credit adds to what we owe, debit takes away.
_SIGNED = case(
    (LedgerEntry.direction == "credit", LedgerEntry.amount_minor),
    else_=-LedgerEntry.amount_minor,
)


@dataclass(frozen=True, slots=True)
class Balance:
    owed_minor: int
    """Earned, fees already deducted, not yet sent."""
    paid_minor: int
    """Actually reached their bank, all time."""
    pending_minor: int
    """Raised and waiting on a transfer."""
    fees_minor: int
    """What Stockpot has kept, all time."""
    earned_minor: int
    """Gross sales before the fee, all time."""
    currency: str


async def balance(session: AsyncSession, *, restaurant_id: uuid.UUID) -> Balance:
    """What this kitchen has earned, been charged, and been paid."""
    currency = get_settings().currency

    owed = (
        await session.execute(
            select(func.coalesce(func.sum(_SIGNED), 0)).where(
                LedgerEntry.restaurant_id == restaurant_id,
                LedgerEntry.payout_id.is_(None),
                LedgerEntry.kind.in_(PAYABLE_KINDS),
            )
        )
    ).scalar_one()

    earned = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0)).where(
                LedgerEntry.restaurant_id == restaurant_id,
                LedgerEntry.kind == "sale_payable",
            )
        )
    ).scalar_one()

    fees = (
        await session.execute(
            select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0)).where(
                LedgerEntry.restaurant_id == restaurant_id,
                LedgerEntry.kind == "fee",
            )
        )
    ).scalar_one()

    by_status = dict(
        (
            await session.execute(
                select(Payout.status, func.coalesce(func.sum(Payout.amount_minor), 0))
                .where(Payout.restaurant_id == restaurant_id)
                .group_by(Payout.status)
            )
        ).all()
    )

    return Balance(
        owed_minor=int(owed),
        paid_minor=int(by_status.get("paid", 0)),
        pending_minor=int(by_status.get("pending", 0)),
        fees_minor=int(fees),
        earned_minor=int(earned),
        currency=currency,
    )


async def statement(
    session: AsyncSession, *, restaurant_id: uuid.UUID, limit: int = 100
) -> list[LedgerEntry]:
    """Every line for this kitchen, newest first — buying as well as selling."""
    return list(
        (
            await session.execute(
                select(LedgerEntry)
                .where(LedgerEntry.restaurant_id == restaurant_id)
                .order_by(LedgerEntry.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )


async def list_payouts(
    session: AsyncSession, *, restaurant_id: uuid.UUID, limit: int = 50
) -> list[Payout]:
    return list(
        (
            await session.execute(
                select(Payout)
                .where(Payout.restaurant_id == restaurant_id)
                .order_by(Payout.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )


# ==========================================================================
# Raising a payout
# ==========================================================================


@dataclass(frozen=True, slots=True)
class PayoutOutcome:
    payout: Payout | None
    detail: str

    @property
    def raised(self) -> bool:
        return self.payout is not None


def _idempotency_key(restaurant_id: uuid.UUID, entry_ids: list[uuid.UUID]) -> str:
    """Stable for a given set of claimed lines.

    Derived from what is actually being settled rather than from the clock, so
    the same request genuinely collides instead of quietly making a second row.
    """
    digest = hashlib.sha256(
        (f"{restaurant_id}:" + ",".join(sorted(str(i) for i in entry_ids))).encode()
    ).hexdigest()
    return f"payout:{digest[:40]}"


async def _key_for_attempt(
    session: AsyncSession, base: str
) -> tuple[str, Payout | None]:
    """The key this attempt should use, and any payout that already owns it.

    ⚠️ A FAILED ATTEMPT MUST NOT BLOCK A NEW ONE, and this is the whole reason
    the function exists.

    The base key is derived from the ledger line ids, which do NOT change when
    a failed payout releases them. So after a bank rejection the next cash-out
    derives exactly the same key, collides with the dead payout, and hands it
    straight back — the balance says the money is owed while every attempt to
    send it returns "already raised". The seller could never be paid again.
    Found by `scripts/payout-walkthrough.sh`; the unit tests had checked the
    balance came back but never tried to cash out afterwards.

    So: a live payout on this key is a genuine duplicate and is returned. If
    every previous attempt failed, this is a retry and gets its own key.
    """
    previous = (
        (
            await session.execute(
                select(Payout)
                .where(Payout.idempotency_key.startswith(base))
                .order_by(Payout.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not previous:
        return base, None

    live = [p for p in previous if p.status != "failed"]
    if live:
        return live[-1].idempotency_key, live[-1]

    # Every prior attempt on these exact lines failed. Number the retry so it
    # is still deterministic — two racers see the same history and derive the
    # same key, so the unique index still catches one of them.
    return f"{base}:r{len(previous)}", None


async def request_payout(
    session: AsyncSession,
    rail: PayoutRail,
    *,
    restaurant_id: uuid.UUID,
    idempotency_key: str | None = None,
) -> PayoutOutcome:
    """Sweep everything currently owed to this kitchen into one payout.

    Returns an outcome with `payout=None` when there is nothing to send. That
    is an ordinary answer, not an error — pressing "cash out" twice should say
    "nothing owed", not fail.
    """
    account = await get_payout_account(session, restaurant_id=restaurant_id)
    if account is None:
        raise NoPayoutAccount("Tell us where to send your money before cashing out.")

    # ---- 1. lock the payable lines -------------------------------------
    #
    # FOR UPDATE, so a second request for the same kitchen waits here rather
    # than reading the same rows. When it wakes, Postgres re-checks the WHERE
    # against the committed row, `payout_id` is no longer NULL, and it claims
    # nothing.
    locked = (
        (
            await session.execute(
                select(LedgerEntry)
                .where(
                    LedgerEntry.restaurant_id == restaurant_id,
                    LedgerEntry.payout_id.is_(None),
                    LedgerEntry.kind.in_(PAYABLE_KINDS),
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    amount = sum(
        e.amount_minor if e.direction == "credit" else -e.amount_minor for e in locked
    )
    if amount <= 0:
        return PayoutOutcome(
            payout=None,
            detail=(
                "Nothing to send just now. Money appears here once a delivery "
                "you sold has been confirmed and the buyer's card is charged."
            ),
        )

    entry_ids = [e.id for e in locked]

    # ---- 2. an identical request already handled? -----------------------
    if idempotency_key:
        # An explicit key is the caller's own promise about what counts as the
        # same request, so it is taken at face value.
        key = idempotency_key
        already = (
            await session.execute(select(Payout).where(Payout.idempotency_key == key))
        ).scalar_one_or_none()
    else:
        key, already = await _key_for_attempt(
            session, _idempotency_key(restaurant_id, entry_ids)
        )

    if already is not None:
        return PayoutOutcome(
            payout=already,
            detail="This payout was already raised. Nothing further was sent.",
        )

    # ---- 3. the payout row, then claim the lines onto it ----------------
    payout = Payout(
        restaurant_id=restaurant_id,
        amount_minor=amount,
        currency=get_settings().currency,
        status="pending",
        rail=rail.name,
        idempotency_key=key,
        destination_masked=account.masked,
        destination_name=account.account_name,
        destination_method=account.method,
    )
    session.add(payout)
    await session.flush()

    claimed = (
        await session.execute(
            update(LedgerEntry)
            .where(
                LedgerEntry.id.in_(entry_ids),
                # Belt and braces. The lock above already guarantees this; the
                # predicate means that even without it the database refuses to
                # move a line that another payout has taken.
                LedgerEntry.payout_id.is_(None),
            )
            .values(payout_id=payout.id)
            .returning(LedgerEntry.id)
        )
    ).all()

    if len(claimed) != len(entry_ids):
        # Someone got there first. Do not send a penny on a partial claim.
        raise PayoutError(
            "Another payout claimed these earnings while this one was being "
            "raised. Nothing was sent — try again."
        )

    await session.flush()

    # ---- 4. hand it to the rail -----------------------------------------
    try:
        result = await rail.send(
            PayoutRequest(
                payout_id=str(payout.id),
                amount_minor=amount,
                currency=payout.currency,
                destination=_destination(account),
                idempotency_key=key,
                memo=f"Stockpot earnings, {len(entry_ids)} lines",
            )
        )
    except PayoutRailError as exc:
        # Outcome unknown. Leave it pending and claimed — a retry resumes it
        # rather than a transport wobble being recorded as a refusal.
        log.exception("payout.rail_errored", payout_id=str(payout.id))
        return PayoutOutcome(
            payout=payout,
            detail=f"Raised, but the rail could not be reached: {exc}",
        )

    if result.state == "failed":
        await _release(session, payout, reason=result.detail)
        return PayoutOutcome(payout=payout, detail=result.detail)

    payout.status = result.state
    payout.reference = result.reference
    if result.state == "paid":
        payout.paid_at = datetime.now(UTC)
    await session.flush()

    log.info(
        "payout.raised",
        payout_id=str(payout.id),
        restaurant_id=str(restaurant_id),
        amount_minor=amount,
        lines=len(entry_ids),
        rail=rail.name,
        status=payout.status,
    )
    return PayoutOutcome(payout=payout, detail=result.detail)


async def _release(session: AsyncSession, payout: Payout, *, reason: str) -> None:
    """Hand the money back to the "still owed" pile.

    Without this a bank rejection would leave the lines marked settled and the
    seller would never be paid — a silent loss.
    """
    await session.execute(
        update(LedgerEntry)
        .where(LedgerEntry.payout_id == payout.id)
        .values(payout_id=None)
    )
    payout.status = "failed"
    payout.failure_reason = reason
    await session.flush()
    log.warning("payout.failed", payout_id=str(payout.id), reason=reason)


# ==========================================================================
# Finishing it off — the operator's side
# ==========================================================================


async def mark_paid(
    session: AsyncSession, *, payout_id: uuid.UUID, reference: str
) -> Payout:
    """Record that the transfer really went, with the bank's reference.

    ⚠️ IDEMPOTENT. Pressing the button twice must not imply two transfers. The
    second press returns the existing row untouched, keeping the FIRST
    reference — that is the one that matches the bank statement.
    """
    reference = reference.strip()
    if not reference:
        raise PayoutError(
            "A bank reference is required. It is what lets the seller check "
            "the money against their own statement."
        )

    payout = await session.get(Payout, payout_id)
    if payout is None:
        raise PayoutError("No such payout.")

    if payout.status == "paid":
        return payout

    if payout.status == "failed":
        raise PayoutError(
            "This payout failed and its earnings went back into the balance. "
            "Raise a new one rather than marking this paid."
        )

    payout.status = "paid"
    payout.reference = reference
    payout.paid_at = datetime.now(UTC)
    await session.flush()
    log.info(
        "payout.paid",
        payout_id=str(payout_id),
        amount_minor=payout.amount_minor,
        reference=reference,
    )
    return payout


async def mark_failed(
    session: AsyncSession, *, payout_id: uuid.UUID, reason: str
) -> Payout:
    """The transfer did not go. The money becomes owed again."""
    payout = await session.get(Payout, payout_id)
    if payout is None:
        raise PayoutError("No such payout.")
    if payout.status == "paid":
        raise PayoutError(
            "This payout is already paid. Money that has left the bank cannot "
            "be un-sent here — record a correction instead."
        )
    if payout.status == "failed":
        return payout

    await _release(session, payout, reason=reason.strip() or "no reason given")
    return payout


@dataclass(frozen=True, slots=True)
class Due:
    restaurant_id: uuid.UUID
    restaurant: str
    amount_minor: int
    currency: str
    destination_masked: str | None
    destination_name: str | None
    destination_method: str | None
    payout_id: uuid.UUID
    raised_at: datetime


async def payouts_awaiting_transfer(session: AsyncSession) -> list[Due]:
    """Everyone waiting on a human, oldest first. The operator's worklist."""
    rows = (
        await session.execute(
            select(Payout, Restaurant.name)
            .join(Restaurant, Restaurant.id == Payout.restaurant_id)
            .where(Payout.status == "pending")
            .order_by(Payout.created_at.asc())
        )
    ).all()
    return [
        Due(
            restaurant_id=p.restaurant_id,
            restaurant=name,
            amount_minor=p.amount_minor,
            currency=p.currency,
            destination_masked=p.destination_masked,
            destination_name=p.destination_name,
            destination_method=p.destination_method,
            payout_id=p.id,
            raised_at=p.created_at,
        )
        for p, name in rows
    ]
