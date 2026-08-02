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

import asyncio
import contextlib
import uuid
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_restaurant
from app.brain.waste import DEFAULT_WINDOW_DAYS, estimate_waste
from app.clients import pos_store
from app.clients.inventory.square import (
    PRODUCTION_BASE as SQUARE_PRODUCTION,
)
from app.clients.inventory.square import (
    SANDBOX_BASE as SQUARE_SANDBOX,
)
from app.clients.inventory.square import (
    SquareInventorySource,
)
from app.clients.prava.base import PravaError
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
from app.settlement import open_standing_authorisation
from app.sync.service import sync_restaurant

log = structlog.get_logger("app.api.onboarding")

router = APIRouter(prefix="/onboarding", tags=["onboarding"])

# Someone is watching a spinner while this runs. Long enough for a real
# catalog and a month of orders, short enough that a dead Square does not
# look like a hung app.
SYNC_ON_CONNECT_TIMEOUT_SECONDS = 25.0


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
    # What actually arrived from the till, so the screen can say so instead
    # of showing a silent tick. None means the pull did not happen.
    pulled: dict | None = None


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
        # ⚠️ `account_id` IS THE SQUARE LOCATION ID, not a label.
        #
        # Every read is scoped to it, so a made-up value means asking Square
        # about somebody else's location — which comes back 403 FORBIDDEN and
        # reads like a bad token. It defaulted to the string "unknown", and
        # the web form never asked for one at all, so connecting a perfectly
        # good key could never pull anything. Found live on 2 Aug.
        #
        # Resolve the real one from the token instead. Nobody should have to
        # know their location id to connect a till.
        account_id = body.account_id
        if not account_id:
            try:
                settings = get_settings()
                square = SquareInventorySource(
                    body.access_token,
                    base_url=(
                        SQUARE_SANDBOX
                        if settings.square_environment == "sandbox"
                        else SQUARE_PRODUCTION
                    ),
                )
                try:
                    account_id = await square.location_id()
                finally:
                    await square.aclose()
            except Exception as exc:  # noqa: BLE001 - report it, do not crash
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Could not read that Square account. Is the token right, "
                    f"and does it have a location? ({type(exc).__name__})",
                ) from exc

        try:
            await pos_store.save_connection(
                session,
                restaurant_id=me.id,
                provider="square",
                account_id=account_id,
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

        # ⚠️ PULL THE DATA NOW. Connecting used to save the token and stop, so
        # you pasted a real till key and got an empty kitchen — no menu, no
        # sales, nothing to count, and no way to tell whether it had worked.
        #
        # `sync_restaurant` is idempotent (items upsert, known orders skip,
        # usage recomputes), so a retry is safe.
        #
        # ⚠️ AND IT MUST NOT COST YOU THE CONNECTION. A slow or broken Square
        # is not a reason to throw away the token you just pasted. On failure
        # the connection stays and the answer says the sync is still to come.
        pulled: dict | None = None
        note = ""
        # ⚠️ READ THE ID NOW, WHILE THE OBJECT IS STILL LOADED.
        #
        # `session.rollback()` EXPIRES every ORM object attached to the
        # session. Touching `me.id` afterwards fires a lazy load — inside a
        # broken transaction — and raises MissingGreenlet, turning a handled
        # Square outage into a 500. It took three attempts to find, because
        # the traceback points at the logging line, not at the rollback.
        my_id = str(me.id)
        try:
            # ⚠️ `asyncio.timeout`, NOT `asyncio.wait_for`.
            #
            # wait_for runs the coroutine in a NEW TASK, and the SQLAlchemy
            # async session cannot cross that boundary — it blew up with
            # "MissingGreenlet: greenlet_spawn has not been called" the first
            # time this ran against a real Square key. `timeout` is a context
            # manager and spawns nothing.
            async with asyncio.timeout(SYNC_ON_CONNECT_TIMEOUT_SECONDS):
                result = await sync_restaurant(session, restaurant_id=uuid.UUID(my_id))
            await session.commit()
            pulled = {
                "items": result.items_upserted,
                "orders": result.orders_inserted,
                "days_of_usage": result.usage_rows,
            }
            note = (
                f" Pulled {result.items_upserted} dishes and "
                f"{result.orders_inserted} sales."
                if result.orders_inserted
                else (
                    f" Pulled {result.items_upserted} dishes, but no sales yet — "
                    "Square cannot backdate, so a new account starts empty."
                )
            )
        except Exception as exc:  # noqa: BLE001 - see the note above
            # ⚠️ NAME THE CLASS, DO NOT str() IT. Formatting a SQLAlchemy
            # error can itself touch the connection, and doing that while
            # handling a failed transaction raised MissingGreenlet — turning
            # a handled problem into a 500. Caught live on 2 Aug.
            kind = type(exc).__name__
            with contextlib.suppress(Exception):
                # Already failing — a rollback that also fails must not mask it.
                await session.rollback()
            log.exception(
                "onboarding.sync_on_connect_failed",
                restaurant_id=my_id,
                error_type=kind,
            )
            note = " Your till is connected; we could not read it just yet."

        return ConnectPosResponse(
            connected=True,
            provider="square",
            detail=f"Square connected.{note}",
            pulled=pulled,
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
    # ⚠️ ONLY STOCK A PERSON COUNTED. Starting with sample sales writes stock
    # too, so this used to tick "count what is on your shelf" for a shelf
    # nobody had looked at — and the guided setup then skipped that screen.
    has_stock = (
        await session.execute(
            select(func.count())
            .select_from(StockSnapshot)
            .where(
                StockSnapshot.restaurant_id == me.id,
                StockSnapshot.source == "counted",
            )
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
    currency = get_settings().currency

    # ⚠️ A TICK MEANS THE OWNER DID IT. Nothing else earns one.
    #
    # Steps 4 and 6 used to be hardcoded `"done": True` — they ticked because
    # a DEFAULT existed, not because anything had happened, so a brand new
    # kitchen opened on two green ticks against things nobody had touched.
    # That is the screen telling a small lie, and it is the kind of lie a
    # judge notices.
    #
    # So every step now says which sort of thing it is:
    #
    #   task — the owner does it. Has a tick, and something to click.
    #   fact — simply true. Stated, never ticked. "5 kitchens are trading
    #          right now" is true and useful, but it is not YOUR to-do.
    #
    # `detail` is what the OWNER reads. It used to carry `POST /stock/count`,
    # which is a note to me, not an instruction to a chef.
    steps = [
        {
            "step": 1,
            "name": "Connect your sales",
            "kind": "task",
            "done": pos is not None,
            "gate": True,
            "detail": pos.provider if pos else None,
            # When the till was last read, so a screen can say "updated 12
            # minutes ago" instead of leaving people wondering whether the
            # 30-minute worker is alive.
            "last_synced_at": (
                pos.last_synced_at.isoformat() if pos and pos.last_synced_at else None
            ),
        },
        {
            "step": 2,
            "name": "See what you waste",
            "kind": "task",
            # Done when there is USAGE to compute from, not when a POS is
            # connected. Seeded history counts, and keying off the connection
            # reported a working waste number as "not done".
            "done": has_usage,
            "gate": False,
            "detail": (
                "Built from what you actually sold."
                if has_usage
                else "Needs your sales first."
            ),
        },
        {
            "step": 3,
            "name": "A market to trade in",
            "kind": "fact",
            "done": market > 0,
            "gate": False,
            "detail": (
                f"{market} auction{'s' if market != 1 else ''} open right now"
                if market
                else "Quiet at the moment. One will open when a kitchen has spare food."
            ),
        },
        {
            "step": 4,
            "name": "Let your agent trade for real",
            "kind": "task",
            # ⚠️ Was hardcoded True. This is the GRADUATION — it is done when
            # the owner turns shadow mode off, and not one moment sooner.
            "done": not me.shadow_mode,
            "gate": False,
            "detail": (
                "Trading for real."
                if not me.shadow_mode
                else "Watching only — it decides and records, but spends nothing."
            ),
        },
        {
            "step": 5,
            "name": "Count what is on your shelf",
            "kind": "task",
            "done": has_stock,
            "gate": False,
            "detail": (
                "Counted."
                if has_stock
                else "So your agent knows what you can actually sell."
            ),
        },
        {
            "step": 6,
            "name": "Spending limit",
            # A FACT, not a to-do. There is always a limit; the question is
            # only whether you want a different one.
            "kind": "fact",
            "done": True,
            "gate": False,
            "detail": (
                f"Trades under {money(me.auto_threshold_minor, currency)} happen "
                "on their own. Anything bigger asks you first."
            ),
        },
        {
            "step": 7,
            "name": "Link your phone",
            "kind": "task",
            "done": contact is not None,
            "gate": False,
            "detail": (
                contact.handle
                if contact
                else "Get a text when a trade needs your say-so."
            ),
        },
        {
            "step": 9,
            "name": "Where you are, and how far you go",
            # ⚠️ A STEP, NOT AN EXTRA, AND THAT WAS THE MISTAKE.
            #
            # It first shipped beside the card and the bank details, on the
            # reasoning that those are optional too. They genuinely are: a
            # kitchen that only sells never needs a card, and one that only
            # buys never needs a payout account. Location is not like that.
            # EVERY trade needs somebody to drive, so it matters to everyone.
            #
            # And it fails OPEN. With no location we cannot judge distance, so
            # anyone at any distance may trade with you — which made the one
            # setting that protects an owner from a 200km delivery the one
            # hidden off the main path. Samrat asked why on 2 Aug and there
            # was no good answer.
            "kind": "task",
            "done": me.lat is not None and me.lng is not None,
            "gate": False,
            "detail": (
                f"Delivering up to {int(me.deliver_radius_m / 1000)}km, "
                f"accepting from up to {int(me.accept_radius_m / 1000)}km."
                if me.lat is not None and me.lng is not None
                else "Not set, so any kitchen can trade with you — however far away."
            ),
        },
        {
            "step": 8,
            "name": "Where to send the payment request",
            # ⚠️ DONE ON THE EMAIL ALONE, deliberately. A card can also be
            # authorised up front (`POST /onboarding/mandate`), but that lapses
            # quickly — ticking a step on something that reliably expires would
            # be a tick that stops meaning anything.
            # Checking it also costs a Prava call, and this endpoint runs on
            # every page load.
            "kind": "task",
            "done": me.owner_email is not None,
            "gate": False,
            "detail": (
                me.owner_email
                if me.owner_email
                else "We ask for your card only when you have won a trade."
            ),
        },
    ]
    return {
        "restaurant": me.name,
        "shadow_mode": me.shadow_mode,
        # The raw figure as well as the sentence, so a screen that lets you
        # CHANGE it does not have to parse "₹1,000.00" back out of English.
        "auto_threshold_minor": me.auto_threshold_minor,
        "currency": currency,
        "steps": steps,
        "blocked": [s["name"] for s in steps if s["gate"] and not s["done"]],
    }


def prava_client_for(settings) -> tuple[object, bool]:
    """The Prava client, and whether it is the real one.

    ⚠️ THE FAKE IS NOT A LIE ON SCREEN. Everything that uses this reports
    `live` back, so a page can say "this is the sandbox" rather than showing a
    sandbox approval as though a real card were authorised.
    """
    if settings.prava_secret_key and settings.prava_base_url:
        from app.clients.prava import HttpPravaClient

        return HttpPravaClient(), True

    from app.clients.prava.fake import FakePravaClient

    return FakePravaClient(), False


def prava_is_sandbox(settings) -> bool:
    """Is no real money reachable from here?

    ⚠️ THIS IS NOT `not live`, AND CONFUSING THE TWO HID A FEATURE.

    `live` above means "the real Prava client rather than the recorded-fixture
    fake". Pointed at `sandbox.api.prava.space` with a test key, `live` is
    TRUE — the client is real, the money is not. A screen asking "is this
    safe to show a test card on?" needs this instead, and using `live` for it
    hid the test card on the one environment that wants it.
    """
    url = (settings.prava_base_url or "").lower()
    key = settings.prava_secret_key or ""
    if not url or not key:
        return True  # the fake — nothing can move
    return "sandbox" in url or key.startswith("sk_test_")


class MandateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Defaults to the kitchen's own spending limit rather than a number we
    # invented for them.
    cap_minor: int | None = Field(default=None, ge=0, le=100_000_000)


@router.post("/mandate")
async def open_card_authorisation(
    body: MandateRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Step 8, the optional half. Authorise a card before any trade exists.

    ⚠️ A HEAD START, NEVER A GUARANTEE. The mandate lasts 7 days, but one
    real charge about two hours after the passkey came back "expired
    authorization" (docs/05-RISKS.md, 31 Jul). That is a lower bound, not a
    measured window — Prava publishes no figure and we never tested in
    between. When it lapses, `find_mandate_for_user`
    stops returning it and the trade path opens a fresh one exactly as it does
    today. Nothing breaks — but every caller must SAY so, because a tick that
    quietly stopped meaning anything is worse than no tick at all.
    """
    settings = get_settings()
    # ⚠️ PRAVA REQUIRES A REAL ADDRESS — an empty one comes back as a flat
    # "Invalid request body", which tells the owner nothing. Found live on
    # 2 Aug with a kitchen that had not set one. Say which field is missing
    # and where to fix it, rather than passing a provider error through.
    payer_email = me.owner_email or settings.owner_email
    if not payer_email:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Add the email your card is under first — that is where the "
            "approval gets sent.",
        )

    cap = body.cap_minor if body.cap_minor is not None else me.auto_threshold_minor
    client, live = prava_client_for(settings)
    try:
        url = await open_standing_authorisation(
            client, restaurant=me, cap_minor=cap, currency=settings.currency
        )
    except PravaError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Could not reach the card provider: {exc}",
        ) from exc
    finally:
        await client.aclose()

    return {
        "approve_url": url,
        "cap_minor": cap,
        "currency": settings.currency,
        "live": live,
        "sandbox": prava_is_sandbox(settings),
        "detail": (
            f"Approve up to {money(cap, settings.currency)} with your passkey. "
            "Nothing is taken now, and nothing is taken until food is delivered."
        ),
        # Said in the response, not only in the UI, so any client that renders
        # this cannot accidentally present it as permanent.
        "expires_note": (
            "Card approvals do not last long — we have seen one already dead "
            "two hours after approving it, and the real limit may be shorter. "
            "If yours has lapsed when you win a trade, we simply ask again."
        ),
    }


@router.get("/mandate")
async def card_authorisation_status(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Live from Prava. Deliberately NOT part of `/onboarding/state`, which
    runs on every page load — a third-party call there would put Prava in the
    path of the whole website."""
    settings = get_settings()
    client, live = prava_client_for(settings)
    try:
        found = await client.find_mandate_for_user(f"stockpot-{me.id}")
    except PravaError as exc:
        # A provider outage is not a setup failure. Say what is unknown.
        log.warning("onboarding.mandate_status_failed", error=str(exc))
        return {
            "authorised": False,
            "unknown": True,
            "live": live,
            "sandbox": prava_is_sandbox(settings),
            "detail": f"Could not check with the card provider: {exc}",
        }
    finally:
        await client.aclose()

    if found is None:
        return {
            "authorised": False,
            "unknown": False,
            "live": live,
            "sandbox": prava_is_sandbox(settings),
            "detail": "No card approved yet. This is optional — you can do it later.",
        }
    return {
        "authorised": True,
        "unknown": False,
        "live": live,
        "sandbox": prava_is_sandbox(settings),
        "cap_minor": found.approved_amount_minor,
        "remaining_minor": found.remaining_minor,
        "currency": found.currency,
        "detail": (
            f"Approved up to {money(found.approved_amount_minor, found.currency)}. "
            "These do not last long — if it has lapsed by the time you win a "
            "trade, we ask again."
        ),
    }


@router.post("/sync")
async def sync_now(
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Refresh this kitchen's till right now.

    The 30-minute worker keeps things current on its own. This is the button
    for a human who does not want to wait — the useful half of "only sync when
    someone looks", without the half that leaves an unattended agent trading on
    stale numbers.
    """
    my_id = str(me.id)  # read before any rollback can expire the object
    connection = (
        (
            await session.execute(
                select(PosConnection).where(PosConnection.restaurant_id == me.id)
            )
        )
        .scalars()
        .first()
    )
    if connection is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "There is no till connected to refresh yet.",
        )
    if connection.provider not in ("square", "marketman"):
        return {
            "synced": False,
            "detail": (
                "This kitchen is running on sample sales, so there is no till "
                "to read. Connect Square to pull real figures."
            ),
        }

    try:
        async with asyncio.timeout(SYNC_ON_CONNECT_TIMEOUT_SECONDS):
            result = await sync_restaurant(session, restaurant_id=uuid.UUID(my_id))
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - a vendor outage is not our 500
        kind = type(exc).__name__
        with contextlib.suppress(Exception):
            await session.rollback()
        log.exception("onboarding.manual_sync_failed", restaurant_id=my_id)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Could not reach your till just now ({kind}). Nothing was changed.",
        ) from exc

    return {
        "synced": True,
        "items": result.items_upserted,
        "orders": result.orders_inserted,
        "detail": (
            f"Pulled {result.orders_inserted} new sales."
            if result.orders_inserted
            else "Already up to date — nothing new since last time."
        ),
    }


class PaymentEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Deliberately a pattern, not pydantic's EmailStr — that needs the
    # `email-validator` package, and a new dependency is not worth one field
    # (TIER 1 rule 6). This rejects the typos that matter; the address is
    # proved real by Prava mailing it, not by us.
    email: str = Field(
        min_length=3,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$",
    )


@router.post("/payment-email")
async def set_payment_email(
    body: PaymentEmailRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Step 8. Who to ask for payment when this kitchen wins a trade.

    ⚠️ THIS DOES NOT STORE A CARD. Authorising one early IS possible — see
    `POST /onboarding/mandate` — but it lapses quickly, so knowing where to
    send the request is the part that keeps working.

    Before this there was ONE `OWNER_EMAIL` setting shared by every kitchen,
    so once real people signed up every payment request would have gone to the
    same person.
    """
    me.owner_email = str(body.email)
    await session.commit()

    log.info("onboarding.payment_email_set", restaurant_id=str(me.id))
    return {
        "owner_email": me.owner_email,
        "detail": (
            f"When you win a trade, the payment request goes to {me.owner_email}. "
            "Nothing is charged until the food is in your hands."
        ),
    }


class SpendingLimitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_minor: int = Field(
        ge=0,
        le=100_000_000,
        description="trades under this go through on their own; above it, we ask",
    )


@router.post("/spending-limit")
async def set_spending_limit(
    body: SpendingLimitRequest,
    session: AsyncSession = Depends(get_session),
    me: Restaurant = Depends(current_restaurant),
) -> dict:
    """Step 6. How much the agent may spend without asking.

    This endpoint did not exist, which is why the step could only ever show a
    hardcoded tick against a default nobody had chosen. Zero is allowed and
    means "ask me about everything" — a real answer, not an error.
    """
    me.auto_threshold_minor = body.amount_minor
    await session.commit()

    currency = get_settings().currency
    log.info(
        "onboarding.spending_limit_set",
        restaurant_id=str(me.id),
        amount_minor=body.amount_minor,
    )
    return {
        "auto_threshold_minor": me.auto_threshold_minor,
        "detail": (
            "Every trade will ask you first."
            if body.amount_minor == 0
            else f"Trades under {money(body.amount_minor, currency)} happen on "
            "their own. Anything bigger asks you first."
        ),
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
                .where(
                    StockSnapshot.restaurant_id == me.id,
                    # ⚠️ COUNTED, not merely present. Sample stock is a guess
                    # by definition, and this guard exists precisely to stop
                    # real money going out against a guess.
                    StockSnapshot.source == "counted",
                )
            )
        ).scalar_one()
        == 0
    ):
        # Trading on guessed stock spends real money on a guess.
        #
        # ⚠️ THE OWNER READS THIS. It used to end "— POST /stock/count", which
        # is a note to a developer, not something to show a chef.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Count what is on your shelf first. Trading for real on a guessed "
            "shelf would spend real money on a guess.",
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
