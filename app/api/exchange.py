"""Exchange HTTP endpoints — enough to drive a full auction with curl (P4-06).

No agents here. This is the engine, driven by hand, so we can prove it works
before adding intelligence on top of it. That is the Phase 4 gate.

IMPORTANT: no LLM call may ever be made from a request handler. It would block
the event loop and freeze the dashboard mid-demo.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_restaurant, forbid_impersonation
from app.api.schemas import (
    BidResponse,
    ClearingResponse,
    CreateListingRequest,
    ListingResponse,
    PlaceBidRequest,
)
from app.bus import make_redis
from app.config import get_settings
from app.db import get_session
from app.exchange import service
from app.exchange.bidding import ListingKind
from app.models import Bid, Charge, Listing, Restaurant

router = APIRouter(prefix="/exchange", tags=["exchange"])


def _listing_response(row: Listing) -> ListingResponse:
    return ListingResponse(
        listing_id=str(row.id),
        restaurant_id=str(row.restaurant_id),
        kind=row.kind,
        item_id=str(row.item_id),
        qty=row.qty,
        unit=row.unit,
        currency=row.currency,
        status=row.status,
        closes_at=row.closes_at,
        winner_bid_id=str(row.winner_bid_id) if row.winner_bid_id else None,
        # Only ever exposed for SURPLUS.
        reserve_minor=row.reserve_minor if row.kind == "SURPLUS" else None,
    )


def _bid_response(row: Bid) -> BidResponse:
    return BidResponse(
        bid_id=str(row.id),
        listing_id=str(row.listing_id),
        restaurant_id=str(row.restaurant_id),
        price_minor=row.price_minor,
        currency=row.currency,
        qty=row.qty,
        status=row.status,
        created_at=row.created_at,
    )


@router.post("/listings", response_model=ListingResponse, status_code=201)
async def create_listing(
    body: CreateListingRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> ListingResponse:
    forbid_impersonation(body.restaurant_id, me)
    redis = make_redis()
    try:
        listing = await service.create_listing(
            session,
            redis,
            restaurant_id=me.id,
            kind=ListingKind(body.kind),
            item_id=uuid.UUID(body.item_id),
            qty=body.qty,
            unit=body.unit,
            reserve_minor=body.reserve_minor,
            currency=body.currency or get_settings().currency,
            closes_in_seconds=body.closes_in_seconds,
        )
    finally:
        await redis.aclose()
    return _listing_response(listing)


@router.get("/listings", response_model=list[ListingResponse])
async def list_listings(
    status_filter: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[ListingResponse]:
    stmt = select(Listing).order_by(Listing.created_at.desc()).limit(100)
    if status_filter:
        stmt = stmt.where(Listing.status == status_filter)
    rows = (await session.execute(stmt)).scalars().all()
    return [_listing_response(r) for r in rows]


@router.get("/listings/{listing_id}", response_model=ListingResponse)
async def get_listing(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> ListingResponse:
    row = await session.get(Listing, listing_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such listing")
    return _listing_response(row)


@router.get("/listings/{listing_id}/bids", response_model=list[BidResponse])
async def get_bids(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[BidResponse]:
    rows = (
        (
            await session.execute(
                select(Bid).where(Bid.listing_id == listing_id).order_by(Bid.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [_bid_response(r) for r in rows]


@router.post("/listings/{listing_id}/bids", response_model=BidResponse, status_code=201)
async def place_bid(
    listing_id: uuid.UUID,
    body: PlaceBidRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> BidResponse:
    # The bidder is whoever holds the key. A restaurant_id in the body is a
    # claim, not a credential — this used to be the only thing identifying a
    # bidder, which let anyone bid as anyone.
    forbid_impersonation(body.restaurant_id, me)
    redis = make_redis()
    try:
        bid = await service.place_bid(
            session,
            redis,
            listing_id=listing_id,
            restaurant_id=me.id,
            price_minor=body.price_minor,
            currency=body.currency or get_settings().currency,
            qty=body.qty,
        )
    except service.ListingNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except service.BidRejected as exc:
        # 422 with the machine-readable code, so the dashboard can print the
        # human reason next to the refused bid.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"rejection": str(exc.rejection), "reason": exc.reason},
        ) from exc
    finally:
        await redis.aclose()
    return _bid_response(bid)


@router.post("/listings/{listing_id}/close", response_model=ClearingResponse)
async def close_listing(
    listing_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> ClearingResponse:
    """Close early, by hand. The scheduler does this on the timer; this exists
    so a demo does not have to wait, and so P4-06 can be driven with curl.

    ONLY the restaurant that posted the listing may close it. Anyone being able
    to close any auction lets an attacker freeze the bidding at a moment that
    suits them and pick the winner.
    """
    owner_check = await session.get(Listing, listing_id)
    if owner_check is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such listing")
    if owner_check.restaurant_id != me.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "only the seller may close this listing"
        )
    redis = make_redis()
    try:
        listing = await service.close_listing(session, redis, listing_id=listing_id)
    except service.ListingNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    finally:
        await redis.aclose()

    winning_price = None
    if listing.winner_bid_id:
        winner = await session.get(Bid, listing.winner_bid_id)
        winning_price = winner.price_minor if winner else None

    return ClearingResponse(
        listing_id=str(listing.id),
        status=listing.status,
        winner_bid_id=str(listing.winner_bid_id) if listing.winner_bid_id else None,
        winning_price_minor=winning_price,
        reason="cleared" if listing.winner_bid_id else "no_winner",
    )


@router.get("/settled")
async def settled(session: AsyncSession = Depends(get_session)) -> dict:
    """How much money this market has actually moved, all time.

    ⚠️ THE MARKET SCREEN USED TO COUNT THIS ITSELF, AND GOT IT WRONG.

    It summed the charge events that happened to arrive while that browser tab
    was open. The feed replays a fixed window of recent history, and the brain
    opens auctions every thirty seconds — so within minutes the window is all
    auction churn and every delivery has scrolled out of it. Money had moved,
    the ledger said so, and the screen said ₹0.00. A figure that is only true
    if you were watching at the right moment is worse than no figure.

    Counts SUCCEEDED charges only. A charge row is not a payment — that is the
    entire reason `status` exists on that table.

    Deliberately open: it is one aggregate number about a market whose whole
    point is being watched, and it names no kitchen and no trade.
    """
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Charge.amount_minor), 0),
                func.count(Charge.id),
                func.min(Charge.currency),
            ).where(Charge.status == "succeeded")
        )
    ).one()
    return {
        "total_minor": int(row[0]),
        "charges": int(row[1]),
        "currency": row[2] or "INR",
    }
