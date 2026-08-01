"""Onboarding — the first two minutes of a new kitchen's life.

    POST /onboarding/pos        step 1 — connect a till. THE ONE GATE.
    GET  /onboarding/waste      step 2 — what you throw away
    POST /onboarding/link-code  step 7 — a code that links your phone
    GET  /onboarding/state      where this kitchen has got to

`docs/plans/onboarding.md` is the design. The ordering principle behind it is
that **only connecting Square is a gate** — everything else is progressive, and
a kitchen that stops halfway still keeps what it has.

Identity is the API key OR the website's service path — see `app/api/auth.py`.
Signing up now creates a kitchen of its own (`POST /kitchens`), so these are no
longer questions about a hypothetical account.
"""

from __future__ import annotations

from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_restaurant
from app.brain.waste import DEFAULT_WINDOW_DAYS, estimate_waste
from app.clients import pos_store
from app.config import get_settings
from app.db import get_session
from app.models import (
    Listing,
    OwnerContact,
    PosConnection,
    Restaurant,
    StockSnapshot,
    UsageDaily,
)
from app.onboarding import linking, starter
from app.security.crypto import EncryptionNotConfigured

log = structlog.get_logger("app.api.onboarding")

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def money(minor: int, currency: str) -> str:
    symbol = {"INR": "₹", "USD": "$", "GBP": "£", "EUR": "€"}.get(
        currency, currency + " "
    )
    return f"{symbol}{minor / 100:,.2f}"


@router.get("/waste")
async def waste(
    window_days: int = Query(DEFAULT_WINDOW_DAYS, ge=1, le=730),
    spoilage_rate: float | None = Query(
        None, ge=0, le=1, description="override the assumed rate, e.g. 0.06"
    ),
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Step 2. The first number a kitchen ever sees, from its own sales.

    ⚠️ EVERY FIELD THAT IS INFERRED SAYS SO. `basis` is "estimate", the
    assumption is returned alongside the answer, and `spoilage_rate` lets the
    owner replace our guess with a figure they actually know. Presenting this
    as measured would be the single most damaging thing on the screen.
    """
    estimate = await estimate_waste(
        session,
        restaurant_id=me.id,
        window_days=window_days,
        rate_override=Decimal(str(spoilage_rate))
        if spoilage_rate is not None
        else None,
        currency=get_settings().currency,
    )

    if estimate.days_with_data == 0:
        return {
            "basis": "estimate",
            "ready": False,
            "message": (
                "No sales yet. Connect Square and this fills in — it is built "
                "from what you actually sold."
            ),
            "window_days": window_days,
        }

    worst = estimate.worst
    unpriced = [i.sku for i in estimate.items if not i.priced]

    return {
        # Said first, so no caller can render the number without the caveat.
        "basis": "estimate",
        "ready": True,
        "headline": (
            f"About {money(estimate.total_wasted_minor, estimate.currency)} "
            f"went in the bin over {estimate.days_with_data} days."
        ),
        "total_wasted_minor": estimate.total_wasted_minor,
        "currency": estimate.currency,
        "window_days": estimate.window_days,
        "days_with_data": estimate.days_with_data,
        "worst_item": (
            {
                "sku": worst.sku,
                "name": worst.name,
                "used_qty": str(worst.used_qty),
                "wasted_qty": str(worst.wasted_qty),
                "unit": worst.unit,
                "wasted_minor": worst.wasted_minor,
                "sentence": (
                    f"You used {worst.used_qty}{worst.unit} of {worst.name}. "
                    f"About {worst.wasted_qty}{worst.unit} never got cooked."
                ),
            }
            if worst
            else None
        ),
        "items": [
            {
                "sku": i.sku,
                "name": i.name,
                "unit": i.unit,
                "used_qty": str(i.used_qty),
                "wasted_qty": str(i.wasted_qty),
                "wasted_minor": i.wasted_minor,
                "spoilage_rate": str(i.spoilage_rate),
                "shelf_life_days": i.shelf_life_days,
                "priced": i.priced,
            }
            for i in estimate.items
        ],
        # THE WORKING. This is what makes the headline defensible.
        "how_we_got_this": {
            "method": (
                "Your own sales from Square, expanded into ingredients through "
                "the recipe map, multiplied by an assumed spoilage rate."
            ),
            "measured": "what you sold",
            "assumed": "how much of it spoiled — nothing measures this",
            "spoilage_rate_used": (
                str(spoilage_rate)
                if spoilage_rate is not None
                else "banded by shelf life"
            ),
            "bands": {
                "3 days or less": "15%",
                "4-7 days": "10%",
                "8-30 days": "5%",
                "over 30 days": "1%",
            },
            "adjust": "pass ?spoilage_rate=0.06 to use your own figure",
            "items_with_no_reference_price": unpriced,
            "note": (
                "Items with no reference price are counted in quantity but "
                "contribute nothing to the money figure. We do not invent a "
                "price to make the number bigger."
            ),
        },
    }


class LinkCodeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    expires_in_seconds: int
    sms_link: str
    instructions: str


class ConnectPosRequest(BaseModel):
    """Two ways to pass step 1, and only two."""

    # "square" needs a real access token. "sample" writes a starter history so
    # a new kitchen is not staring at an empty screen.
    provider: str = Field(default="sample", pattern="^(square|sample)$")
    access_token: str | None = None
    account_id: str | None = None


class ConnectPosResponse(BaseModel):
    connected: bool
    provider: str
    detail: str
    starter_history: dict | None = None


@router.post("/pos", response_model=ConnectPosResponse)
async def connect_pos(
    body: ConnectPosRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> ConnectPosResponse:
    """Step 1 — the ONE gate. Everything else in onboarding is progressive.

    ⚠️ `sample` IS NOT A FAKE SQUARE CONNECTION. It records the provider as
    `fake`, which is a value the schema already knows, and the starter orders
    it writes are labelled `"source": "generated"` so `GET /data-sources`
    never counts them as real sales. A demo that quietly passes made-up
    numbers off as real trading is the one thing this project must not do.
    """
    if body.provider == "square":
        if not body.access_token:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "an access token is required to connect Square",
            )
        try:
            await pos_store.save_connection(
                session,
                restaurant_id=me.id,
                provider="square",
                account_id=body.account_id or "unknown",
                access_token=body.access_token,
            )
        except EncryptionNotConfigured as exc:
            # Never write the token in the clear instead.
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"cannot store the token safely: {exc}",
            ) from exc
        await session.commit()
        log.info(
            "onboarding.pos_connected", restaurant_id=str(me.id), provider="square"
        )
        return ConnectPosResponse(
            connected=True,
            provider="square",
            detail="Square connected. Your sales will sync from here.",
        )

    # --- sample -----------------------------------------------------------
    await pos_store.save_connection(
        session,
        restaurant_id=me.id,
        provider="fake",
        account_id=f"sample-{me.id}",
        # Not a credential. There is no account behind this and nothing will
        # ever be sent to it — the column is NOT NULL and encrypted, so it
        # gets a value that says exactly what it is.
        access_token="sample-data-no-real-account",
    )
    history = await starter.give_starter_history(session, me.id)
    await session.commit()

    log.info("onboarding.pos_connected", restaurant_id=str(me.id), provider="sample")
    return ConnectPosResponse(
        connected=True,
        provider="sample",
        detail=(
            "Started with sample sales so you can see the app work. "
            "Connect Square whenever you are ready and it will use your real "
            "figures instead."
        ),
        starter_history=history,
    )


@router.post("/link-code", response_model=LinkCodeResponse)
async def link_code(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> LinkCodeResponse:
    """Step 7. Mint a single-use code that binds a phone to THIS kitchen.

    The response carries an `sms:` link so the page can open Messages with the
    body pre-filled — two taps, and the send doubles as proof the number is
    real and belongs to them.
    """
    settings = get_settings()
    code = await linking.issue(session, restaurant_id=me.id)
    await session.commit()

    number = settings.linq_phone_number or ""
    body = linking.message_body(code)
    return LinkCodeResponse(
        code=code,
        expires_in_seconds=linking.TTL_SECONDS,
        sms_link=f"sms:{number}&body={linking.quote(body)}",
        instructions=(
            f"Text “{body}” to {number or 'our number'} from the phone you want "
            "alerts on. The code works once and expires in "
            f"{linking.TTL_SECONDS // 60} minutes."
        ),
    )


@router.get("/state")
async def state(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Where this kitchen has got to. Drives the checklist on screen.

    Deliberately reports what IS, not what SHOULD BE — a step nobody has done
    is "todo", never an error. Only step 1 is a gate.
    """
    pos = (
        (
            await session.execute(
                select(PosConnection).where(PosConnection.restaurant_id == me.id)
            )
        )
        .scalars()
        .first()
    )
    has_stock = (
        await session.execute(
            select(func.count())
            .select_from(StockSnapshot)
            .where(StockSnapshot.restaurant_id == me.id)
        )
    ).scalar_one() > 0
    contact = (
        (
            await session.execute(
                select(OwnerContact).where(
                    OwnerContact.restaurant_id == me.id,
                    OwnerContact.opted_out_at.is_(None),
                )
            )
        )
        .scalars()
        .first()
    )
    market = (
        await session.execute(
            select(func.count()).select_from(Listing).where(Listing.status == "open")
        )
    ).scalar_one()
    # Step 2 is done when there is USAGE to compute from — not when a POS is
    # connected. Seeded history counts, and reporting otherwise would call a
    # working waste number "not done".
    has_usage = (
        await session.execute(
            select(func.count())
            .select_from(UsageDaily)
            .where(UsageDaily.restaurant_id == me.id)
        )
    ).scalar_one() > 0

    steps = [
        {
            "step": 1,
            "name": "connect a POS",
            "done": pos is not None,
            "gate": True,
            "detail": pos.provider if pos else None,
        },
        {
            "step": 2,
            "name": "see your waste number",
            # Done when there is USAGE to compute from, not when a POS is
            # connected. Seeded history counts, and keying off the connection
            # reported a working waste number as "not done".
            "done": has_usage,
            "gate": False,
            "detail": "GET /onboarding/waste",
        },
        {
            "step": 3,
            "name": "a market to trade in",
            "done": market > 0,
            "gate": False,
            "detail": f"{market} open auctions",
        },
        {
            "step": 4,
            "name": "agent watching (shadow mode)",
            "done": True,
            "gate": False,
            "detail": "watching only" if me.shadow_mode else "trading for real",
        },
        {
            "step": 5,
            "name": "confirm your stock",
            "done": has_stock,
            "gate": False,
            "detail": "POST /stock/count",
        },
        {
            "step": 6,
            "name": "set a spending limit",
            "done": True,
            "gate": False,
            "detail": money(me.auto_threshold_minor, get_settings().currency),
        },
        {
            "step": 7,
            "name": "link your phone",
            "done": contact is not None,
            "gate": False,
            "detail": contact.handle if contact else None,
        },
        {
            "step": 8,
            "name": "authorise a card",
            "done": False,
            "gate": False,
            "detail": "asked only when a trade is waiting",
        },
    ]
    return {
        "restaurant": me.name,
        "shadow_mode": me.shadow_mode,
        "steps": steps,
        "blocked": [s["name"] for s in steps if s["gate"] and not s["done"]],
    }


class ShadowModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    watching: bool = Field(
        description="true = watch only, false = trade for real",
    )


@router.post("/shadow-mode")
async def set_shadow_mode(
    body: ShadowModeRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Step 4. Turn real trading on, once the owner has seen what the agent
    would have done."""
    if (
        not body.watching
        and (
            await session.execute(
                select(func.count())
                .select_from(StockSnapshot)
                .where(StockSnapshot.restaurant_id == me.id)
            )
        ).scalar_one()
        == 0
    ):
        # Trading on guessed stock spends real money on a guess.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "confirm your stock before trading for real — POST /stock/count",
        )

    me.shadow_mode = body.watching
    await session.commit()
    log.info("onboarding.shadow_mode", restaurant_id=str(me.id), watching=body.watching)
    return {
        "shadow_mode": me.shadow_mode,
        "message": (
            "Your agent is watching and will not buy or sell."
            if me.shadow_mode
            else "Your agent is trading for real, within your limit."
        ),
    }
