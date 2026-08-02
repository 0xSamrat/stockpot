"""P8-03 — the agent asks a human before it spends.

`Restaurant.auto_threshold_minor` has said "above this, iMessage approval"
since the first migration. This is that.

    agent wants to bid ₹2,068          2,068 > threshold
    -> ask(): row created, then texted
    -> owner taps 👍                    reaction.added
    -> resolve(): approved              the bid goes in
    -> owner taps 👎 / texts NO         rejected, reason recorded
    -> nobody answers                   EXPIRED, and the market moves on

THE EXPIRY IS THE IMPORTANT PART. A live market cannot wait on a phone. If the
owner is not looking at it, the approval lapses, the agent records "no answer"
and the auction closes as it always would. A silent phone must never be able to
freeze the exchange — that is a hung demo with no error on screen, which is the
worst failure mode this project has.

⚠️ NOT IMPORTED BY `app/exchange/`. The matching engine stays deterministic and
offline (CLAUDE.md TIER 1 rule 2). Approval gates whether an AGENT BIDS; it
never touches how the exchange clears.

⚠️ THE ROW IS WRITTEN BEFORE THE MESSAGE IS SENT. A unique key on
`(listing_id, restaurant_id)` means a retried tick finds the existing row
rather than texting somebody twice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Approval, Listing, Restaurant
from app.notify.service import contact_for, how_to_answer, money, notify

log = structlog.get_logger("app.approvals")

PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
EXPIRED = "expired"


class ApprovalError(Exception):
    pass


async def needs_approval(
    session: AsyncSession, *, restaurant_id: uuid.UUID, amount_minor: int
) -> bool:
    """Above the owner's own threshold, a human decides."""
    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        return False
    return amount_minor > restaurant.auto_threshold_minor


async def ask(
    session: AsyncSession,
    *,
    listing_id: uuid.UUID,
    restaurant_id: uuid.UUID,
    amount_minor: int,
    currency: str,
    what: str,
    timeout_seconds: int | None = None,
) -> Approval:
    """Create the approval and text the owner. Idempotent.

    Returns the EXISTING row if one is already open, so a scheduler tick that
    runs twice asks once.
    """
    settings = get_settings()
    timeout_seconds = timeout_seconds or settings.approval_timeout_seconds
    expires_at = datetime.now(UTC) + timedelta(seconds=timeout_seconds)

    restaurant = await session.get(Restaurant, restaurant_id)
    threshold = restaurant.auto_threshold_minor if restaurant else 0
    # Ask in the words that phone understands — see notify.how_to_answer.
    contact = await contact_for(session, restaurant_id)
    question = (
        f"Your agent wants to buy {what} for {money(amount_minor, currency)}.\n\n"
        f"That is above your {money(threshold, currency)} limit, so it needs you."
        f"\n\n{how_to_answer(contact.service if contact else None)}\n\n"
        f"No answer in {max(1, timeout_seconds // 60)} min and the agent passes."
    )

    stmt = (
        pg_insert(Approval)
        .values(
            listing_id=listing_id,
            restaurant_id=restaurant_id,
            amount_minor=amount_minor,
            currency=currency,
            question=question,
            status=PENDING,
            expires_at=expires_at,
        )
        .on_conflict_do_nothing(
            index_elements=[Approval.listing_id, Approval.restaurant_id]
        )
        .returning(Approval)
    )
    row = (await session.execute(stmt)).scalar_one_or_none()

    if row is None:
        # Already asked. Do not ask again.
        existing = (
            await session.execute(
                select(Approval).where(
                    Approval.listing_id == listing_id,
                    Approval.restaurant_id == restaurant_id,
                )
            )
        ).scalar_one()
        log.info("approval.already_asked", approval_id=str(existing.id))
        return existing

    # ⚠️ COMMIT THE ASK BEFORE MAKING IT. A text message cannot be un-sent.
    #
    # This used to flush and leave the row inside the caller's transaction, so
    # the order was: write the row, send the text, commit much later. Any
    # failure anywhere else in that transaction rolled the row back while the
    # message was already on somebody's phone — and because the row was gone,
    # the very next tick saw an unasked listing and texted again. Every 35
    # seconds, forever.
    #
    # It is not theoretical: 44 identical "buy 5kg of Paneer?" messages went to
    # a real phone on 2 Aug against an `approvals` table with zero rows in it.
    # Zero rows and 44 sends is the whole bug in one line.
    #
    # So the row is committed first. If the send then fails we have a row that
    # claims an ask that never happened, which costs one missed trade — against
    # a loop that costs somebody their evening. The unique index on
    # (listing_id, restaurant_id) is what makes the committed row a permanent
    # "already asked", and it only means that once it is durable.
    await session.commit()

    result = await notify(
        session,
        restaurant_id=restaurant_id,
        text=question,
        idempotency_key=f"stockpot:approval:{listing_id}:{restaurant_id}",
    )
    row.asked_at = datetime.now(UTC)
    row.linq_message_id = result.message_id

    if not result.sent:
        # Nobody to ask. Rather than blocking a trade forever on a phone that
        # does not exist, this behaves exactly like a timeout — and says so.
        row.status = EXPIRED
        row.answer_source = "timeout"
        row.answered_at = datetime.now(UTC)
        log.info(
            "approval.unreachable",
            approval_id=str(row.id),
            reason=result.reason,
        )
    else:
        log.info(
            "approval.asked",
            approval_id=str(row.id),
            amount_minor=amount_minor,
            provider=result.provider,
            message_id=result.message_id,
        )
    await session.flush()
    return row


async def resolve(
    session: AsyncSession,
    *,
    approval_id: uuid.UUID,
    approved: bool,
    source: str,
) -> Approval:
    """Record a human's answer. Only a PENDING approval can be answered.

    Answering twice is not an error — the FIRST answer stands. A tapback plus
    a "yes" text is one person agreeing once, not two votes.
    """
    row = await session.get(Approval, approval_id, with_for_update=True)
    if row is None:
        raise ApprovalError(f"no approval {approval_id}")

    if row.status != PENDING:
        log.info(
            "approval.already_answered",
            approval_id=str(approval_id),
            already=row.status,
        )
        return row

    row.status = APPROVED if approved else REJECTED
    row.answer_source = source
    row.answered_at = datetime.now(UTC)
    await session.flush()

    log.info(
        "approval.answered",
        approval_id=str(approval_id),
        status=row.status,
        source=source,
        amount_minor=row.amount_minor,
    )
    return row


async def resolve_by_message(
    session: AsyncSession, *, linq_message_id: str, approved: bool, source: str
) -> Approval | None:
    """A tapback names the message it landed on. This is how 👍 finds its
    decision."""
    row = (
        await session.execute(
            select(Approval).where(Approval.linq_message_id == linq_message_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return await resolve(session, approval_id=row.id, approved=approved, source=source)


async def newest_pending_for_handle(
    session: AsyncSession, *, restaurant_id: uuid.UUID
) -> Approval | None:
    """For a plain YES/NO text, which carries no message reference.

    The newest open question is the one a bare "yes" means — the same thing it
    means in any human conversation.
    """
    return (
        await session.execute(
            select(Approval)
            .where(
                Approval.restaurant_id == restaurant_id,
                Approval.status == PENDING,
            )
            .order_by(Approval.asked_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def pending_for(
    session: AsyncSession, *, restaurant_id: uuid.UUID
) -> Approval | None:
    """Any question this kitchen's owner has not answered yet.

    Used to keep the agent to one question at a time. A plain "YES" answers
    the newest open question and nothing else, so having two of them out at
    once means the owner cannot say which they are agreeing to.
    """
    return (
        await session.execute(
            select(Approval)
            .where(
                Approval.restaurant_id == restaurant_id,
                Approval.status == PENDING,
            )
            .order_by(Approval.asked_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def expire_due(
    session: AsyncSession, *, now: datetime | None = None
) -> list[uuid.UUID]:
    """Lapse every approval nobody answered. Called by the scheduler.

    Returns the ids it expired, so the caller can log what the market did
    without a human.
    """
    now = now or datetime.now(UTC)
    rows = (
        (
            await session.execute(
                select(Approval).where(
                    Approval.status == PENDING, Approval.expires_at <= now
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = EXPIRED
        row.answer_source = "timeout"
        row.answered_at = now
        log.info(
            "approval.expired",
            approval_id=str(row.id),
            listing_id=str(row.listing_id),
            amount_minor=row.amount_minor,
        )
    if rows:
        await session.flush()
    return [r.id for r in rows]


async def decision_for(
    session: AsyncSession, *, listing_id: uuid.UUID, restaurant_id: uuid.UUID
) -> Approval | None:
    return (
        await session.execute(
            select(Approval).where(
                Approval.listing_id == listing_id,
                Approval.restaurant_id == restaurant_id,
            )
        )
    ).scalar_one_or_none()


async def describe(session: AsyncSession, listing_id: uuid.UUID) -> str:
    """Short human phrase for the approval message."""
    from app.models import Item

    listing = await session.get(Listing, listing_id)
    if listing is None:
        return "an ingredient"
    item = await session.get(Item, listing.item_id)
    name = item.name if item else "an ingredient"
    return f"{listing.qty}{listing.unit} of {name}"
