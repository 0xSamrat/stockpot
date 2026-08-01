"""The three moments Stockpot speaks to a human.

    ① approval   "spend ₹2,068 on paneer?"   -> needs an answer
    ② the code   "your code is JVG273"       -> the buyer is at a door
    ③ alerts     "sold", "en route", "paid"  -> keeps the phone alive

ONE place decides real-Linq vs fake, and it always says which. A demo that
narrates a text nobody received is the same failure as a demo that narrates a
payment nobody made.

⚠️ NOTHING HERE MAY RAISE INTO THE MARKET. Every send is wrapped: if Linq is
down, rate-limited, or the owner never texted us, the trade still completes and
the screen still works. Messaging is a nicety layered on top of a market that
must run without it.

⚠️ SANDBOX IS INBOUND-FIRST. We can only message a handle that has already
texted us, which is why `owner_contacts` is populated by the webhook and never
by us guessing. No contact -> we log and move on, we do not invent a number.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.linq import LinqClient, LinqError
from app.config import get_settings
from app.models import OwnerContact

log = structlog.get_logger("app.notify")


@dataclass(frozen=True, slots=True)
class NotifyResult:
    """What actually happened. `sent` False is normal, not an error."""

    sent: bool
    provider: str
    reason: str
    message_id: str | None = None
    handle: str | None = None

    @property
    def is_real(self) -> bool:
        return self.provider == "linq"


def build_client() -> LinqClient:
    """Real client when a key is set, the fake otherwise — and the fake calls
    itself `fake-linq` so nothing downstream can mistake the two."""
    settings = get_settings()
    if settings.linq_api_key:
        from app.clients.linq import HttpLinqClient

        return HttpLinqClient()
    from app.clients.linq.fake import FakeLinqClient

    return FakeLinqClient()


async def contact_for(
    session: AsyncSession, restaurant_id: uuid.UUID
) -> OwnerContact | None:
    """The phone that speaks for this restaurant, if one has texted us."""
    return (
        await session.execute(
            select(OwnerContact)
            .where(
                OwnerContact.restaurant_id == restaurant_id,
                OwnerContact.opted_out_at.is_(None),
            )
            .order_by(OwnerContact.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def notify(
    session: AsyncSession,
    *,
    restaurant_id: uuid.UUID,
    text: str,
    idempotency_key: str | None = None,
    client: LinqClient | None = None,
) -> NotifyResult:
    """Text a restaurant's owner. Never raises.

    `idempotency_key` is passed to Linq, so a retried scheduler tick cannot
    send the same sentence twice — the same guarantee as the charge path, for
    the same reason (CLAUDE.md rule 5 in spirit: retries must be free).
    """
    contact = await contact_for(session, restaurant_id)
    if contact is None:
        # The overwhelmingly common case in sandbox, and NOT a failure: nobody
        # has texted us, so there is nobody we are allowed to text.
        log.info("notify.no_contact", restaurant_id=str(restaurant_id))
        return NotifyResult(False, "none", "nobody has texted this restaurant's line")

    owns = client is None
    client = client or build_client()
    try:
        sent = await client.send_text(
            to=contact.handle, text=text, idempotency_key=idempotency_key
        )
    except LinqError as exc:
        # Loud in the log, silent to the market.
        log.warning(
            "notify.failed",
            restaurant_id=str(restaurant_id),
            error=str(exc)[:200],
        )
        return NotifyResult(False, client.provider, f"linq refused: {exc}"[:200])
    except Exception as exc:  # noqa: BLE001 - messaging must never break a trade
        log.exception("notify.crashed", restaurant_id=str(restaurant_id))
        return NotifyResult(False, client.provider, f"unexpected: {exc}"[:200])
    finally:
        if owns:
            await client.aclose()

    if contact.chat_id is None and sent.chat_id:
        contact.chat_id = sent.chat_id
        await session.flush()

    return NotifyResult(
        True, client.provider, "sent", message_id=sent.message_id, handle=contact.handle
    )


# ==========================================================================
# ② the delivery code
# ==========================================================================


async def send_delivery_code(
    session: AsyncSession,
    *,
    buyer_id: uuid.UUID,
    listing_id: uuid.UUID,
    code: str,
    qty: str,
    unit: str,
    item_name: str,
    seller_name: str,
) -> NotifyResult:
    """The code, to the phone of the person who will be standing at the door.

    ⚠️ The plaintext code exists for one instant and is never stored or logged.
    It is passed in rather than re-read, because it CANNOT be re-read — only
    its keyed digest is kept. Do not log `code` here or anywhere.
    """
    text = (
        f"Your {item_name} is on its way — {qty}{unit} from {seller_name}.\n\n"
        f"Delivery code: {code}\n\n"
        "Tell this to the driver when they arrive. Do not send it to them — "
        "saying it out loud in person is what proves they are really there."
    )
    result = await notify(
        session,
        restaurant_id=buyer_id,
        text=text,
        # One code per listing, so a redelivered close event cannot text twice.
        idempotency_key=f"stockpot:code:{listing_id}",
    )
    # Note that a code went out. NEVER what it was.
    log.info(
        "notify.delivery_code",
        listing_id=str(listing_id),
        sent=result.sent,
        provider=result.provider,
    )
    return result


# ==========================================================================
# ③ alerts
# ==========================================================================


async def send_sold(
    session: AsyncSession,
    *,
    seller_id: uuid.UUID,
    listing_id: uuid.UUID,
    item_name: str,
    qty: str,
    unit: str,
    price_minor: int,
    currency: str,
    buyer_name: str,
) -> NotifyResult:
    return await notify(
        session,
        restaurant_id=seller_id,
        text=(
            f"Sold: {qty}{unit} {item_name} to {buyer_name} "
            f"for {money(price_minor, currency)}.\n"
            "It would have gone in the bin. You will be paid when it arrives."
        ),
        idempotency_key=f"stockpot:sold:{listing_id}",
    )


async def send_enroute(
    session: AsyncSession,
    *,
    buyer_id: uuid.UUID,
    listing_id: uuid.UUID,
    seller_name: str,
) -> NotifyResult:
    return await notify(
        session,
        restaurant_id=buyer_id,
        text=(
            f"{seller_name} has set off. Have your delivery code ready — "
            "the driver needs to hear it from you."
        ),
        idempotency_key=f"stockpot:enroute:{listing_id}",
    )


async def send_charged(
    session: AsyncSession,
    *,
    buyer_id: uuid.UUID,
    listing_id: uuid.UUID,
    amount_minor: int,
    currency: str,
    ordered_qty: str,
    accepted_qty: str,
    unit: str,
    full_price_minor: int,
) -> NotifyResult:
    short = accepted_qty != ordered_qty
    body = f"Paid {money(amount_minor, currency)}."
    if short:
        body += (
            f"\n\nYou ordered {ordered_qty}{unit} and {accepted_qty}{unit} was "
            f"usable, so you were charged for what arrived — not the "
            f"{money(full_price_minor, currency)} you would have paid up front."
        )
    return await notify(
        session,
        restaurant_id=buyer_id,
        text=body,
        idempotency_key=f"stockpot:charged:{listing_id}",
    )


# ==========================================================================
# Asking the same question in the right words for the phone holding it
# ==========================================================================


def how_to_answer(service: str | None) -> str:
    """The instruction line, matched to what that phone can actually do.

    iMessage gets tapbacks; RCS and SMS do not. Telling an Android owner to
    "tap 👍" is telling them to do something their phone cannot do, and telling
    an iPhone owner to type YES throws away the one-gesture answer that makes
    this feel like magic on stage.

    ⚠️ THE WORDING NARROWS, THE ACCEPTANCE DOES NOT. Whatever this says, the
    webhook still accepts a tapback, a typed YES/NO, and a 👍 sent as an
    ordinary message. Being strict about what we ASK and liberal about what we
    ACCEPT is the whole reason the 31 Jul emoji miss only cost one round trip.
    """
    if service == "iMessage":
        return (
            "Press and hold this message, then tap 👍 to approve or 👎 to refuse.\n"
            "(Typing YES or NO works too.)"
        )
    if service in ("RCS", "SMS", "MMS"):
        # No tapbacks on either. Do not mention them.
        return "Reply YES to approve, or NO to refuse."
    # Unknown — nobody has told us the transport yet. Offer both.
    return "👍 to approve, 👎 to refuse. Or reply YES or NO."


def money(minor: int, currency: str) -> str:
    symbol = {"INR": "₹", "USD": "$", "GBP": "£", "EUR": "€"}.get(
        currency, currency + " "
    )
    return f"{symbol}{minor / 100:,.2f}"


def now() -> datetime:
    return datetime.now(UTC)
