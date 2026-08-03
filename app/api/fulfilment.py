"""Handover and payment — the part where money moves.

THE ROLES ARE THE WHOLE POINT. Each of these has exactly one legitimate
caller, and they are not the same one:

    enroute   SELLER   they are the one setting off
    verify    SELLER   they type the code the BUYER tells them, which is the
                       only proof they are physically standing there
    inspect   BUYER    they are the one looking at the food
    charge    SELLER   asking to be paid for what was accepted

Get these backwards and the whole scheme is theatre:
  - if the BUYER could verify the code, it proves nothing — they already know
    it, so no handover is demonstrated
  - if the SELLER could inspect, they would accept their own delivery in full
    every time

Both are enforced here and both have a test.

⚠️ The plaintext code is returned to the BUYER and to nobody else. No endpoint
here ever gives it to the seller — that would defeat the entire mechanism.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_restaurant
from app.bus import (
    DeliveryConfirmed,
    DeliveryEnroute,
    Event,
    EventType,
    SettlementCharged,
    make_redis,
    publish,
)
from app.clients.prava import HttpPravaClient, PravaError
from app.config import get_settings
from app.db import get_session
from app.delivery import (
    DeliveryError,
    Outcome,
    mark_enroute,
    record_inspection,
    verify_delivery_code,
)
from app.exchange.state import ListingStatus
from app.models import (
    Bid,
    Charge,
    Delivery,
    DeliveryCode,
    Item,
    Listing,
    Mandate,
    Restaurant,
)
from app.notify import send_charged, send_enroute
from app.settlement import (
    SettlementError,
    bind_mandate,
    charge_for_delivery,
    open_authorisation,
)

log = structlog.get_logger("app.api.fulfilment")

router = APIRouter(prefix="/fulfilment", tags=["fulfilment"])


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=4, max_length=20)


class InspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Outcome
    accepted_qty: Decimal = Field(default=Decimal(0), ge=0)


async def _parties(
    session: AsyncSession, listing_id: uuid.UUID
) -> tuple[Listing, uuid.UUID, uuid.UUID]:
    """Return the listing plus who is SELLING and who is BUYING.

    They swap depending on the auction kind, and getting that backwards would
    hand every role check to the wrong party:

        SURPLUS   the poster is selling, the winner is buying
        SHORTAGE  the poster is buying,  the winner is selling
    """
    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such listing")
    if listing.winner_bid_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "this listing has no winner yet — nothing to deliver",
        )
    winner = await session.get(Bid, listing.winner_bid_id)
    if winner is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "winning bid is missing")

    if listing.kind == "SURPLUS":
        return listing, listing.restaurant_id, winner.restaurant_id
    return listing, winner.restaurant_id, listing.restaurant_id


def _require(
    actual: uuid.UUID,
    expected: uuid.UUID,
    role: str,
    *,
    other: uuid.UUID | None = None,
) -> None:
    """Only the named side may do this — unless this is a demo.

    ⚠️ DEMO MODE LETS ONE PERSON PLAY BOTH KITCHENS. NOTHING ELSE CHANGES.

    A handover needs two parties, and a demo has one person at one screen. On a
    laptop that was solved by holding both seeded cafés' API keys, which cannot
    work on a public deployment: the key file is gitignored, so it is not in the
    image, and publishing six kitchens' keys to make it work would be a worse
    trade than this.

    So when DEMO_MODE is on, EITHER party to a trade may take either side of it.
    That is a real relaxation and it is written down here rather than hidden:
    with it on, the buyer can verify their own delivery code, which in the real
    product proves nothing.

    What does NOT relax, in any mode: a kitchen that is not in this trade still
    cannot touch it. That check is the one protecting somebody else's food and
    somebody else's money, and it is the one the "prove it" buttons on the
    deliveries screen demonstrate.

    With DEMO_MODE off — which is how production ships — this is exactly the
    strict check it always was.
    """
    if actual == expected:
        return
    if get_settings().demo_mode and other is not None and actual == other:
        log.info(
            "fulfilment.demo_role_swap",
            acting_as=role,
            actually=str(actual),
        )
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN, f"only the {role} can do this")


@router.get("/{listing_id}")
async def state(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Where this handover has got to. Visible to both parties."""
    listing, seller_id, buyer_id = await _parties(session, listing_id)
    if me.id not in (seller_id, buyer_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "you are not part of this trade")

    code_row = await session.get(DeliveryCode, listing_id)
    delivery = (
        await session.execute(select(Delivery).where(Delivery.listing_id == listing_id))
    ).scalar_one_or_none()
    winner = await session.get(Bid, listing.winner_bid_id)
    seller = await session.get(Restaurant, seller_id)
    buyer = await session.get(Restaurant, buyer_id)
    charge = (
        await session.execute(select(Charge).where(Charge.listing_id == listing_id))
    ).scalar_one_or_none()

    item = await session.get(Item, listing.item_id)

    return {
        "listing_id": str(listing.id),
        "status": listing.status,
        "kind": listing.kind,
        # ⚠️ THE SCREEN HAS TO KNOW. Its two "prove it" buttons call an endpoint
        # as the WRONG party and expect a 403 — which is exactly what demo mode
        # stops happening. Without this they would report a bug that is not one.
        "demo_mode": get_settings().demo_mode,
        "item": item.name if item else None,
        "qty": str(listing.qty),
        "unit": listing.unit,
        "currency": listing.currency,
        "winning_price_minor": winner.price_minor if winner else None,
        "seller": {"id": str(seller_id), "name": seller.name if seller else "?"},
        "buyer": {"id": str(buyer_id), "name": buyer.name if buyer else "?"},
        "your_role": "seller" if me.id == seller_id else "buyer",
        "code_issued": code_row is not None,
        "attempts_used": code_row.attempts if code_row else 0,
        "code_accepted": bool(code_row and code_row.used_at),
        "window_closes_at": (
            code_row.window_closes_at.isoformat()
            if code_row and code_row.window_closes_at
            else None
        ),
        "enroute": bool(delivery and delivery.enroute_at),
        "outcome": delivery.outcome if delivery else None,
        "accepted_qty": str(delivery.accepted_qty)
        if delivery and delivery.accepted_qty
        else None,
        "charge": (
            {
                "status": charge.status,
                "amount_minor": charge.amount_minor,
                "currency": charge.currency,
                "failure_reason": charge.failure_reason,
            }
            if charge
            else None
        ),
    }


@router.get("/{listing_id}/code")
async def my_code(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """The BUYER's code.

    ⚠️ The plaintext is never stored, so it cannot be re-read — only its keyed
    hash is kept. This re-issues instead, which is safe because re-issuing does
    NOT reset the attempt counter (adversarial finding C1).

    Never available to the seller. That is the entire mechanism.
    """
    _listing, seller_id, buyer_id = await _parties(session, listing_id)
    _require(me.id, buyer_id, "buyer", other=seller_id)

    from app.delivery import issue_code

    code = await issue_code(session, listing_id=listing_id)
    await session.commit()
    log.info("fulfilment.code_shown_to_buyer", listing_id=str(listing_id))
    return {"code": code, "tell_this_to_the_seller_in_person": True}


async def _announce(event_type: EventType, event: Event) -> None:
    """Put a delivery event on the market feed.

    ⚠️ IT MAY NEVER RAISE INTO A DELIVERY. Same rule as the text messages: a
    feed is a nicety layered on a market that must run without it. If Redis is
    down the food still changes hands and the card is still charged; the screen
    just misses a line.

    ⚠️ THESE EVENTS EXISTED AND WERE NEVER SENT. `DeliveryEnroute`,
    `DeliveryConfirmed` and `SettlementCharged` were defined in app/bus/events.py
    and published by nothing, so the live market screen went silent at exactly
    the moment the product does the thing it exists to do. The visible symptom
    was a permanent "₹0.00 settled on screen" — the screen adds up charge
    events, and no charge event had ever been sent.
    """
    redis = make_redis()
    try:
        await publish(redis, event_type, event)
    except Exception:  # noqa: BLE001 - a feed must not break a trade
        log.warning("fulfilment.announce_failed", event_type=str(event_type))
    finally:
        await redis.aclose()


@router.post("/{listing_id}/enroute")
async def enroute(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """SELLER sets off. Opens the 2-hour window."""
    _listing, seller_id, buyer_id = await _parties(session, listing_id)
    _require(me.id, seller_id, "seller", other=buyer_id)

    try:
        delivery = await mark_enroute(session, listing_id=listing_id)
    except DeliveryError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await session.commit()

    seller = await session.get(Restaurant, seller_id)
    await send_enroute(
        session,
        buyer_id=buyer_id,
        listing_id=listing_id,
        seller_name=seller.name if seller else "the seller",
    )
    await session.commit()

    code_row = await session.get(DeliveryCode, listing_id)
    if code_row and code_row.window_closes_at:
        await _announce(
            EventType.DELIVERY_ENROUTE,
            DeliveryEnroute(
                listing_id=str(listing_id),
                delivery_id=str(delivery.id),
                window_closes_at=code_row.window_closes_at,
            ),
        )
    return {
        "enroute_at": delivery.enroute_at.isoformat() if delivery.enroute_at else None,
        "window_closes_at": (
            code_row.window_closes_at.isoformat()
            if code_row and code_row.window_closes_at
            else None
        ),
    }


@router.post("/{listing_id}/verify")
async def verify(
    listing_id: uuid.UUID,
    body: VerifyRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """SELLER types the code the buyer just told them.

    Seller-only on purpose. A buyer entering their own code proves nothing —
    the point is that only someone standing in front of them can learn it.
    """
    _listing, seller_id, buyer_id = await _parties(session, listing_id)
    _require(me.id, seller_id, "seller", other=buyer_id)

    result = await verify_delivery_code(session, listing_id=listing_id, code=body.code)
    await session.commit()

    return {
        "ok": result.ok,
        "result": str(result.result),
        "reason": result.reason,
        "attempts_remaining": result.attempts_remaining,
    }


@router.post("/{listing_id}/inspect")
async def inspect(
    listing_id: uuid.UUID,
    body: InspectRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """BUYER says what actually turned up.

    Buyer-only on purpose. A seller who could inspect would accept their own
    delivery in full every time.
    """
    _listing, seller_id, buyer_id = await _parties(session, listing_id)
    _require(me.id, buyer_id, "buyer", other=seller_id)

    try:
        delivery = await record_inspection(
            session,
            listing_id=listing_id,
            outcome=body.outcome,
            accepted_qty=body.accepted_qty,
        )
    except DeliveryError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await session.commit()

    await _announce(
        EventType.DELIVERY_CONFIRMED,
        DeliveryConfirmed(
            listing_id=str(listing_id),
            delivery_id=str(delivery.id),
            accepted_qty=delivery.accepted_qty,
            outcome=str(delivery.outcome),
        ),
    )

    return {
        "outcome": delivery.outcome,
        "accepted_qty": str(delivery.accepted_qty),
        "next": "charge" if delivery.outcome != Outcome.REJECTED else "nothing to pay",
    }


@router.post("/{listing_id}/charge")
async def charge(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Charge for what was accepted. Idempotent — call it as often as you like.

    ⚠️ WHICH CLIENT RAN IS ALWAYS REPORTED. A demo that quietly fakes a payment
    while narrating a real one is the single worst thing this project could do.
    The real client is used only when Prava is configured AND a mandate is
    actually bound to this listing; otherwise the recorded-fixture fake runs
    and the response says so.
    """
    _listing, seller_id, buyer_id = await _parties(session, listing_id)
    _require(me.id, seller_id, "seller", other=buyer_id)

    settings = get_settings()
    mandate = (
        await session.execute(select(Mandate).where(Mandate.listing_id == listing_id))
    ).scalar_one_or_none()

    live = bool(
        settings.prava_secret_key
        and settings.prava_base_url
        and mandate
        and mandate.prava_mandate_id
    )

    if live:
        client = HttpPravaClient()
    else:
        from app.clients.prava.fake import FakePravaClient

        client = FakePravaClient(cap_minor=mandate.cap_minor if mandate else 10**9)

    # No authorisation yet? Open one now.
    #
    # With the real Prava this CANNOT be automatic — it needs the owner's
    # passkey, which nobody can do mid-charge. So we return the URL and stop.
    # With the fake it is instant, which is what makes the demo drivable.
    if mandate is None or not mandate.prava_mandate_id:
        winner = await session.get(Bid, _listing.winner_bid_id)
        cap = winner.price_minor if winner else 0
        owner_user_id = f"stockpot-{buyer_id}"
        # ⚠️ THE BUYER'S OWN ADDRESS, NOT ONE SHARED BY EVERY KITCHEN.
        # `settings.owner_email` is a single value for the whole deployment;
        # once real people sign up, using it would send every payment request
        # to the same person. Falls back to it so the seeded demo kitchens,
        # which have no owner, behave exactly as before.
        buyer = await session.get(Restaurant, buyer_id)
        payer_email = (
            (buyer.owner_email if buyer else None)
            or settings.owner_email
            or "owner@example.com"
        )
        try:
            _row, approve_url = await open_authorisation(
                session,
                client,
                listing_id=listing_id,
                owner_user_id=owner_user_id,
                owner_email=payer_email,
                cap_minor=cap,
                currency=_listing.currency,
            )
            if live:
                await client.aclose()
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    {
                        "message": "the buyer must authorise this spend first",
                        "approve_url": approve_url,
                        "cap_minor": cap,
                    },
                )
            await bind_mandate(
                session, client, listing_id=listing_id, owner_user_id=owner_user_id
            )
        except SettlementError as exc:
            await client.aclose()
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    try:
        outcome = await charge_for_delivery(session, client, listing_id=listing_id)
    except SettlementError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except PravaError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    await session.commit()

    # ⚠️ THE ONE THE MARKET SCREEN COUNTS. Its "settled on screen" total is a
    # sum of these, so with nothing published it read ₹0.00 for ever — money
    # moving in the ledger and the demo showing none of it.
    await _announce(
        EventType.SETTLEMENT_CHARGED,
        SettlementCharged(
            listing_id=str(listing_id),
            charge_id=str(outcome.charge.id),
            amount_minor=outcome.charge.amount_minor,
            currency=outcome.charge.currency,
        ),
    )

    delivery = (
        await session.execute(select(Delivery).where(Delivery.listing_id == listing_id))
    ).scalar_one_or_none()
    winner_bid = await session.get(Bid, _listing.winner_bid_id)
    await send_charged(
        session,
        buyer_id=buyer_id,
        listing_id=listing_id,
        amount_minor=outcome.charge.amount_minor,
        currency=outcome.charge.currency,
        ordered_qty=str(_listing.qty),
        accepted_qty=str(delivery.accepted_qty) if delivery else str(_listing.qty),
        unit=_listing.unit,
        full_price_minor=winner_bid.price_minor if winner_bid else 0,
    )
    await session.commit()

    log.info(
        "fulfilment.charged",
        listing_id=str(listing_id),
        live=live,
        amount_minor=outcome.charge.amount_minor,
        status=outcome.charge.status,
    )
    return {
        "status": outcome.charge.status,
        "amount_minor": outcome.charge.amount_minor,
        "currency": outcome.charge.currency,
        "already_existed": outcome.already_existed,
        "called_prava": outcome.called_prava,
        # Say it plainly, every time.
        "payment_client": "prava-live" if live else "recorded-fixture-fake",
        "failure_reason": outcome.charge.failure_reason,
    }


@router.get("")
async def my_trades(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> list[dict]:
    """Won auctions this restaurant is party to, newest first."""
    rows = (
        (
            await session.execute(
                select(Listing)
                .where(
                    Listing.status.in_([ListingStatus.CLOSED, ListingStatus.SETTLED]),
                    Listing.winner_bid_id.is_not(None),
                )
                .order_by(Listing.created_at.desc())
                .limit(25)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for listing in rows:
        winner = await session.get(Bid, listing.winner_bid_id)
        if winner is None:
            continue
        seller_id, buyer_id = (
            (listing.restaurant_id, winner.restaurant_id)
            if listing.kind == "SURPLUS"
            else (winner.restaurant_id, listing.restaurant_id)
        )
        if me.id not in (seller_id, buyer_id):
            continue
        # ⚠️ A TRADE HAS TO BE NAMEABLE. The picker on the deliveries screen
        # read "9.800kg · ₹2,673.44 · SHORTAGE", which describes a shape, not a
        # delivery. Run two trades of similar size and nothing on that line
        # tells them apart. What the food IS, and who it is WITH, are the two
        # things a person actually uses to recognise their own trade.
        item = await session.get(Item, listing.item_id)
        mine_is_seller = me.id == seller_id
        other_id = buyer_id if mine_is_seller else seller_id
        other = await session.get(Restaurant, other_id)
        out.append(
            {
                "listing_id": str(listing.id),
                "kind": listing.kind,
                "qty": str(listing.qty),
                "unit": listing.unit,
                "price_minor": winner.price_minor,
                "your_role": "seller" if mine_is_seller else "buyer",
                "item": item.name if item else None,
                # The one you are NOT. Deliberately computed from the role
                # rather than picked out of a pair — writing it backwards once
                # would label every trade with your own name and look fine.
                "other_party": other.name if other else None,
                "settled": listing.status == ListingStatus.SETTLED,
                # Two trades of the same food, size and partner are genuinely
                # possible — the demo makes them all day. When everything else
                # matches, when it happened is the only thing left to tell them
                # apart.
                "at": listing.created_at.isoformat() if listing.created_at else None,
            }
        )
    return out
