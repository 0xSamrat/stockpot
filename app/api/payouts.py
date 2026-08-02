"""What a kitchen has earned, and getting it to their bank.

Two audiences, deliberately separated:

  /payouts/…        a kitchen, about its own money
  /admin/payouts/…  whoever actually makes the bank transfers

⚠️ A KITCHEN CAN NEVER MARK ITS OWN PAYOUT PAID. That is the entire control on
the manual rail — the money is not sent by the person asking for it. The admin
routes need `X-Service-Key`, which only the website's server and an operator
hold. Without that split, "paid" would mean "a seller clicked a button".

⚠️ NO RESPONSE ON EITHER SIDE EVER CARRIES AN ACCOUNT NUMBER. Screens and the
operator worklist both get `masked`. The decrypted value exists for exactly as
long as it takes to hand it to a rail.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import SERVICE_KEY_HEADER, current_restaurant, service_call
from app.clients.payouts import get_payout_rail
from app.db import get_session
from app.models import Restaurant
from app.settlement import payouts as service
from app.settlement.fees import split_charge

log = structlog.get_logger("app.api.payouts")

router = APIRouter(prefix="/payouts", tags=["payouts"])
admin_router = APIRouter(prefix="/admin/payouts", tags=["payouts", "admin"])


# ==========================================================================
# Shapes
# ==========================================================================


class AccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: str = Field(pattern="^(bank|upi)$")
    account_name: str = Field(min_length=1, max_length=140)
    # The account number or UPI id. Encrypted the moment it lands.
    account: str = Field(min_length=3, max_length=64)
    ifsc: str | None = Field(default=None, max_length=16)


class AccountOut(BaseModel):
    """Everything a screen is allowed to know about where money goes."""

    configured: bool
    method: str | None = None
    account_name: str | None = None
    masked: str | None = None
    ifsc: str | None = None
    updated_at: datetime | None = None
    note: str


class BalanceOut(BaseModel):
    owed_minor: int
    pending_minor: int
    paid_minor: int
    earned_minor: int
    fees_minor: int
    currency: str
    fee_percent: str
    can_cash_out: bool
    #: One sentence for the top of the screen, written for the owner.
    headline: str


class LineOut(BaseModel):
    id: uuid.UUID
    at: datetime
    kind: str
    direction: str
    amount_minor: int
    currency: str
    memo: str | None
    listing_id: uuid.UUID | None
    settled: bool


class PayoutOut(BaseModel):
    id: uuid.UUID
    at: datetime
    amount_minor: int
    currency: str
    status: str
    rail: str
    automatic: bool
    reference: str | None
    destination_masked: str | None
    paid_at: datetime | None
    failure_reason: str | None
    #: Plain English for this row's state.
    detail: str


class CashOutOut(BaseModel):
    raised: bool
    detail: str
    payout: PayoutOut | None


class MarkPaidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str = Field(min_length=1, max_length=140)


class MarkFailedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class DueOut(BaseModel):
    payout_id: uuid.UUID
    restaurant_id: uuid.UUID
    restaurant: str
    amount_minor: int
    currency: str
    destination_masked: str | None
    destination_name: str | None
    destination_method: str | None
    raised_at: datetime


# ==========================================================================
# Helpers
# ==========================================================================


def _payout_out(row) -> PayoutOut:
    """One payout, with its state written for a person rather than a machine."""
    detail = {
        "pending": (
            "We are sending this to your account. The bank reference appears "
            "here once it has gone."
        ),
        "paid": "Sent. The reference below is what your bank statement shows.",
        "failed": (
            "This did not go through, so the money went back into your "
            "balance. Nothing was lost."
        ),
    }[row.status]
    if row.status == "failed" and row.failure_reason:
        detail = f"{detail} Reason: {row.failure_reason}"

    return PayoutOut(
        id=row.id,
        at=row.created_at,
        amount_minor=row.amount_minor,
        currency=row.currency,
        status=row.status,
        rail=row.rail,
        # A rail whose name is not the automatic one needs a human. Read off
        # the row rather than the current config, so history stays honest.
        automatic=row.rail != "manual",
        reference=row.reference,
        destination_masked=row.destination_masked,
        paid_at=row.paid_at,
        failure_reason=row.failure_reason,
        detail=detail,
    )


def _require_operator(service_key: str | None) -> None:
    if not service_call(service_key):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Marking a payout paid is done by whoever sent the transfer, not "
            "by the kitchen receiving it.",
        )


# ==========================================================================
# A kitchen, about its own money
# ==========================================================================


@router.get("/balance", response_model=BalanceOut)
async def get_balance(
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> BalanceOut:
    b = await service.balance(session, restaurant_id=restaurant.id)
    account = await service.get_payout_account(session, restaurant_id=restaurant.id)
    fee_percent = split_charge(0).fee_percent

    if b.owed_minor > 0 and account is None:
        headline = "You have money waiting. Tell us where to send it."
    elif b.owed_minor > 0:
        headline = "Ready to send to your account."
    elif b.pending_minor > 0:
        headline = "On its way to your bank."
    elif b.paid_minor > 0:
        headline = "All settled up. Nothing outstanding."
    else:
        headline = (
            "Nothing yet. Money appears here when a delivery you sold is confirmed."
        )

    return BalanceOut(
        owed_minor=b.owed_minor,
        pending_minor=b.pending_minor,
        paid_minor=b.paid_minor,
        earned_minor=b.earned_minor,
        fees_minor=b.fees_minor,
        currency=b.currency,
        fee_percent=fee_percent,
        can_cash_out=b.owed_minor > 0 and account is not None,
        headline=headline,
    )


@router.get("/account", response_model=AccountOut)
async def read_account(
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> AccountOut:
    account = await service.get_payout_account(session, restaurant_id=restaurant.id)
    if account is None:
        return AccountOut(
            configured=False,
            note=(
                "Only needed if you sell. Add it whenever you like — your "
                "earnings wait for you either way."
            ),
        )
    return AccountOut(
        configured=True,
        method=account.method,
        account_name=account.account_name,
        masked=account.masked,
        ifsc=account.ifsc,
        updated_at=account.updated_at,
        note=(
            "We have not checked this with your bank — nothing we have can. "
            "Read the last four digits back before your first payout."
        ),
    )


@router.put("/account", response_model=AccountOut)
async def write_account(
    body: AccountIn,
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> AccountOut:
    try:
        await service.set_payout_account(
            session,
            restaurant_id=restaurant.id,
            method=body.method,
            account_name=body.account_name,
            account=body.account,
            ifsc=body.ifsc,
        )
    except service.PayoutError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    await session.commit()
    return await read_account(restaurant=restaurant, session=session)


@router.get("/statement", response_model=list[LineOut])
async def read_statement(
    limit: int = 100,
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> list[LineOut]:
    lines = await service.statement(
        session, restaurant_id=restaurant.id, limit=min(limit, 500)
    )
    return [
        LineOut(
            id=line.id,
            at=line.created_at,
            kind=line.kind,
            direction=line.direction,
            amount_minor=line.amount_minor,
            currency=line.currency,
            memo=line.memo,
            listing_id=line.listing_id,
            settled=line.payout_id is not None,
        )
        for line in lines
    ]


@router.get("", response_model=list[PayoutOut])
async def list_own_payouts(
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> list[PayoutOut]:
    rows = await service.list_payouts(session, restaurant_id=restaurant.id)
    return [_payout_out(r) for r in rows]


@router.post("/cash-out", response_model=CashOutOut)
async def cash_out(
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> CashOutOut:
    """Sweep everything currently owed into one transfer.

    Nothing owed is an ordinary answer, not an error — pressing this twice
    should say "nothing to send", not fail.
    """
    try:
        outcome = await service.request_payout(
            session,
            get_payout_rail(),
            restaurant_id=restaurant.id,
            idempotency_key=idempotency_key,
        )
    except service.NoPayoutAccount as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except service.PayoutError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    await session.commit()
    return CashOutOut(
        raised=outcome.raised,
        detail=outcome.detail,
        payout=_payout_out(outcome.payout) if outcome.payout else None,
    )


# ==========================================================================
# The operator — whoever actually makes the transfers
# ==========================================================================


@admin_router.get("/due", response_model=list[DueOut])
async def list_due(
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    session: AsyncSession = Depends(get_session),
) -> list[DueOut]:
    """Everyone waiting on a bank transfer, oldest first."""
    _require_operator(x_service_key)
    return [
        DueOut(
            payout_id=d.payout_id,
            restaurant_id=d.restaurant_id,
            restaurant=d.restaurant,
            amount_minor=d.amount_minor,
            currency=d.currency,
            destination_masked=d.destination_masked,
            destination_name=d.destination_name,
            destination_method=d.destination_method,
            raised_at=d.raised_at,
        )
        for d in await service.payouts_awaiting_transfer(session)
    ]


@admin_router.post("/{payout_id}/mark-paid", response_model=PayoutOut)
async def mark_payout_paid(
    payout_id: uuid.UUID,
    body: MarkPaidIn,
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    session: AsyncSession = Depends(get_session),
) -> PayoutOut:
    """Record that the transfer really went, with the bank's reference."""
    _require_operator(x_service_key)
    try:
        row = await service.mark_paid(
            session, payout_id=payout_id, reference=body.reference
        )
    except service.PayoutError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    await session.commit()
    return _payout_out(row)


@admin_router.post("/{payout_id}/mark-failed", response_model=PayoutOut)
async def mark_payout_failed(
    payout_id: uuid.UUID,
    body: MarkFailedIn,
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    session: AsyncSession = Depends(get_session),
) -> PayoutOut:
    """The transfer did not go. The money becomes owed again."""
    _require_operator(x_service_key)
    try:
        row = await service.mark_failed(
            session, payout_id=payout_id, reason=body.reason
        )
    except service.PayoutError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    await session.commit()
    return _payout_out(row)
