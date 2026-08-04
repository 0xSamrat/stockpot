"""JUDGE MODE — a stranger types what they ran out of, and watches.

`docs/03-PLAN.md` P10-02: "a stranger on a fresh browser completes it with no
instructions in under 90 seconds." It is on the never-cut list.

Two deliberate choices:

**Plain English is matched by keyword, not by a model.** "I just ran out of
paneer" only has to resolve to a SKU we stock. A keyword match is instant,
free, offline, and cannot be prompt-injected — and the judge is watching the
AGENTS reason, not a parser. If a model ever does this, it decides WHICH item,
never a quantity or a price.

**Payment needs no passkey from the judge.** A budget is pre-approved for
Judge's Café before the demo (one fingerprint, many trades — R8 in
docs/05-RISKS.md). The stranger never has to authenticate anything, and the
money still moves for real.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import build_deliberator
from app.agents.runner import run_market_round
from app.api.auth import optional_restaurant
from app.api.events import broadcaster
from app.brain import store as brain_store
from app.brain.pricing import default_reference_prices, shortage_walkaway_minor
from app.bus import make_redis
from app.db import get_session
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.models import Item, Restaurant

log = structlog.get_logger("app.api.judge")

router = APIRouter(prefix="/judge", tags=["judge"])

JUDGE_RESTAURANT = "Judge's Cafe"
DEFAULT_QTY = "10"
# ⚠️ LONGER THAN THE AGENTS TAKE TO THINK, OR THE WINDOW DOES NOT EXIST.
#
# `run_market_round` below is synchronous: the listing opens, six agents each
# make a real gpt-4o-mini call, and only then does this endpoint return. That
# deliberation measured 28 seconds against a 25-second auction — so the auction
# had already expired 3 seconds before the browser could draw anything, and the
# "your auction is live, go and watch it" card could never once appear.
#
# 90 leaves a usable minute after the slowest deliberation seen. It does not
# buy more bids — every agent has already decided by the time we return — it
# buys the person who asked a chance to look at it before it closes.
AUCTION_SECONDS = 90

# A stranger types this. Cap it before it touches anything.
MAX_REQUEST_CHARS = 200


class ShortageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=2, max_length=MAX_REQUEST_CHARS)


def _match_item(text: str, items: list[Item]) -> Item | None:
    """Find which ingredient a sentence is about.

    Longest name first, so "rice flour" wins over "rice". Word-boundary
    matching, so "garlic naan" does not match an item called "naan" hiding
    inside another word.
    """
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    candidates = sorted(items, key=lambda i: -len(i.sku))
    for item in candidates:
        for needle in {item.sku.replace("_", " "), item.name.lower()}:
            if re.search(rf"\b{re.escape(needle)}\b", cleaned):
                return item
    return None


def _match_qty(text: str) -> str | None:
    """Pull a quantity out if one was typed. '20kg of paneer' -> '20'."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|kilo|kilos|l|litre|litres)?\b", text)
    if not m:
        return None
    qty = m.group(1)
    return qty if 0 < float(qty) <= 500 else None


@router.get("/items")
async def available_items(
    session: AsyncSession = Depends(get_session),
    me: Restaurant | None = Depends(optional_restaurant),
) -> dict:
    """What you can ask for. Shown as chips so nobody has to guess.

    ⚠️ THE SAME KITCHEN THAT WILL POST IT. These chips used to list Judge's
    Café's ingredients whoever was looking, so a signed-in owner could tap one
    their own kitchen has never stocked and get a 422 back from an endpoint
    that had just offered it to them.
    """
    asker = me or await _judge_restaurant(session)
    items = (
        (await session.execute(select(Item).where(Item.restaurant_id == asker.id)))
        .scalars()
        .all()
    )
    return {
        "restaurant": asker.name,
        "items": sorted({i.name for i in items}),
    }


@router.post("/shortage")
async def declare_shortage(
    body: ShortageRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant | None = Depends(optional_restaurant),
) -> dict:
    """The whole demo in one call: understand it, post it, let agents bid.

    Returns as soon as the auction is open and the agents have decided, so the
    browser can show the bids landing. The auction is then closed by the
    scheduler on its timer, exactly as a real one would be.

    ⚠️ THE AUCTION BELONGS TO WHOEVER ASKED FOR IT.

    The restaurant was hard-coded to Judge's Café, which is right for the
    stranger this screen was built for and wrong for everybody else. A
    signed-in owner typing "I need 10 kg of tomato" got a real auction that a
    real seller won — and then could not find it on their deliveries page,
    because they were not party to their own trade. From the outside that
    reads as "my bid vanished".

    So the caller posts it when we know who they are. Judge's Café is the
    fallback for a genuine stranger, and that path is on the never-cut list in
    docs/03-PLAN.md — there is a test that runs it with no headers at all.
    """
    asker = me or await _judge_restaurant(session)
    items = (
        (await session.execute(select(Item).where(Item.restaurant_id == asker.id)))
        .scalars()
        .all()
    )
    if not items:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            (
                "the demo market has not been seeded — run `make seed`"
                if me is None
                else (
                    "Your kitchen has no ingredients yet, so there is nothing "
                    "to ask for. Connect your sales first."
                )
            ),
        )

    # ⚠️ ITEMS BELONG TO A KITCHEN, so this matches against the ASKER's own
    # catalogue. Quietly falling back to Judge's Café's list would post the
    # trade somewhere they cannot reach — which is the whole bug.
    item = _match_item(body.text, items)
    if item is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "message": "I could not tell which ingredient you meant.",
                "try": sorted({i.name for i in items})[:8],
            },
        )

    # If no quantity was typed, ask for about a day and a half of the judge's
    # own usage. A fixed number is wrong for every kitchen: too small and it is
    # not worth a trade, too big and every seller refuses because supplying it
    # would leave THEM short.
    typed = _match_qty(body.text)
    if typed:
        qty_dec = Decimal(typed)
    else:
        rates = await brain_store.usage_rates(
            session, asker.id, today=datetime.now(UTC).date()
        )
        daily = rates.get(item.id, Decimal(0))
        qty_dec = (
            (daily * Decimal("1.5")).quantize(Decimal("0.1"))
            if daily > 0
            else Decimal(DEFAULT_QTY)
        )
    qty = str(qty_dec)

    prices = default_reference_prices()
    walkaway = shortage_walkaway_minor(item.sku, qty_dec, prices=prices)
    if walkaway is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"no reference price for {item.name}",
        )

    redis = make_redis()
    try:
        # ⚠️ TAKE THE MARKET LOCK BEFORE CREATING THE LISTING, NOT INSIDE THE
        # ROUND. Held inside `run_market_round` it came too late: creating the
        # listing already contends with the brain worker's tick, so the
        # deadlock happened before the lock was ever reached — a 500 from this
        # endpoint and a transaction too poisoned to answer anything after it.
        # Taken here it covers the whole request, which is the unit that must
        # not overlap. Transaction-scoped, released on commit or rollback.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:k)"),
            {"k": exchange_service.ROUND_LOCK},
        )

        broadcaster.publish_local(
            "judge.request",
            {
                "text": body.text[:MAX_REQUEST_CHARS],
                "item": item.name,
                "qty": qty,
                "unit": item.unit,
                "at": datetime.now(UTC).isoformat(),
            },
        )

        listing = await exchange_service.create_listing(
            session,
            redis,
            restaurant_id=asker.id,
            kind=ListingKind.SHORTAGE,
            item_id=item.id,
            qty=qty_dec,
            unit=item.unit,
            # The buyer's walk-away price. NEVER shown to sellers — publishing
            # it would let every seller quote one rupee under it.
            reserve_minor=walkaway,
            currency=prices.currency,
            closes_in_seconds=AUCTION_SECONDS,
        )

        # Waits for the round lock rather than skipping: somebody is watching
        # this happen, and a result with no decisions in it is a blank screen.
        turns = await run_market_round(
            session,
            redis,
            build_deliberator(),
            listing_id=listing.id,
            note=body.text,
            wait_for_lock=True,
        )
    finally:
        await redis.aclose()

    bids = [t for t in turns if t.bid]
    log.info(
        "judge.shortage_posted",
        item=item.sku,
        qty=qty,
        considered=len(turns),
        bids=len(bids),
    )

    names = {
        r.id: r.name
        for r in (
            await session.execute(
                select(Restaurant).where(
                    Restaurant.id.in_([t.restaurant_id for t in turns])
                )
            )
        )
        .scalars()
        .all()
    }

    return {
        "listing_id": str(listing.id),
        "item": item.name,
        "qty": qty,
        "unit": item.unit,
        "closes_at": listing.closes_at.isoformat(),
        "considered": len(turns),
        "bids": len(bids),
        "decisions": [
            {
                "restaurant_id": str(t.restaurant_id),
                # The NAME, not just the id. "Cafe Echo bid ₹2,673" is the
                # whole point of this screen; a truncated UUID is not a
                # competitor a judge can root for.
                "restaurant": names.get(t.restaurant_id, "a kitchen"),
                "act": str(t.decision.act),
                "reasoning": t.decision.reasoning,
                "price_minor": t.bid_price_minor,
            }
            for t in turns
        ],
    }


@router.get("/listing/{listing_id}")
async def judge_listing(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Everything the screen needs about one auction, with the names filled in
    so the browser does not have to make six more calls."""
    from app.models import Bid, Listing

    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such listing")

    rows = (
        await session.execute(
            select(Bid, Restaurant.name)
            .join(Restaurant, Restaurant.id == Bid.restaurant_id)
            .where(Bid.listing_id == listing_id)
            .order_by(Bid.price_minor)
        )
    ).all()
    item = await session.get(Item, listing.item_id)

    return {
        "listing_id": str(listing.id),
        "status": listing.status,
        "item": item.name if item else "?",
        "qty": str(listing.qty),
        "unit": listing.unit,
        "currency": listing.currency,
        "winner_bid_id": str(listing.winner_bid_id) if listing.winner_bid_id else None,
        "bids": [
            {
                "bid_id": str(b.id),
                "restaurant": name,
                "price_minor": b.price_minor,
                "status": b.status,
                "won": listing.winner_bid_id == b.id,
            }
            for b, name in rows
        ],
    }


async def _judge_restaurant(session: AsyncSession) -> Restaurant:
    judge = (
        await session.execute(
            select(Restaurant).where(Restaurant.name == JUDGE_RESTAURANT)
        )
    ).scalar_one_or_none()
    if judge is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"'{JUDGE_RESTAURANT}' does not exist — run `make seed`",
        )
    return judge
