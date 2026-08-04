"""One agent's turn: see a listing, decide, bid, write it down.

The split that matters, and it is enforced by the shape of this file:

    perceive     load MY stock, MY usage, MY position on this item   (SQL)
    price        what is this worth, what should I bid               (Python)
    deliberate   should I trade at all, and why                      (model)
    act          place the bid                                       (exchange)
    record       write an agent_decisions row                        (audit)

The model is handed a price it may explain but cannot change. So a stranger's
free text in judge mode can flip a decision, never an amount — and the mandate
cap catches even that.

`agent_decisions` is written for EVERY outcome including abstentions.
`docs/00-SPEC.md`: the audit trail is a product feature, and "we looked and
decided not to" is the most interesting thing an agent says on screen.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.deliberate import Act, AgentContext, Decision, Deliberator
from app.agents.rules import personality_for
from app.brain import store as brain_store
from app.brain.distance import point_for, within_reach
from app.brain.pricing import bid_price_minor, default_reference_prices
from app.bus import Envelope, EventType
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.exchange.state import ListingStatus
from app.models import AgentDecision, Bid, Item, Listing, Restaurant
from app.observability import trace

log = structlog.get_logger("app.agents.runner")

# Defined in app/exchange/service.py, because the auction scheduler takes the
# same lock and app/agents already imports that module. Same key on both sides
# is the whole mechanism — see the note there.
_ROUND_LOCK = exchange_service.ROUND_LOCK


@dataclass(frozen=True, slots=True)
class AgentTurn:
    restaurant_id: uuid.UUID
    listing_id: uuid.UUID
    decision: Decision
    bid_id: uuid.UUID | None
    bid_price_minor: int | None

    @property
    def bid(self) -> bool:
        return self.bid_id is not None


async def consider_listing(
    session: AsyncSession,
    redis: aioredis.Redis,
    deliberator: Deliberator,
    *,
    restaurant_id: uuid.UUID,
    listing_id: uuid.UUID,
    note: str = "",
    today: date | None = None,
    now: datetime | None = None,
) -> AgentTurn | None:
    """One restaurant looks at one listing. Returns None if it is not even
    eligible — its own listing, or already closed.

    `now` is threaded all the way into `place_bid`. `app/exchange/service.py`
    promises "the clock is injected so tests can control it", and until 1 Aug
    that promise stopped here: `today` pinned the DATE for the brain while the
    bid validated against the WALL CLOCK. A test that published a listing at
    midnight and bid on it a moment later therefore passed while the pinned
    date was in the future and failed the instant real time caught up — a bomb
    that went off at midnight rather than a bug anybody wrote that day.
    """
    now = now or datetime.now(UTC)
    today = today or now.date()

    listing = await session.get(Listing, listing_id)
    if listing is None:
        return None
    if listing.restaurant_id == restaurant_id:
        return None  # never bid on your own listing
    if ListingStatus(listing.status) is not ListingStatus.OPEN:
        return None

    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        return None

    listed_item = await session.get(Item, listing.item_id)
    if listed_item is None:
        return None

    # --- perceive: my own position on this sku -------------------------
    positions = {
        p.sku: p for p in await brain_store.current_stock(session, restaurant_id)
    }
    rates = await brain_store.usage_rates(session, restaurant_id, today=today)
    mine = positions.get(listed_item.sku)

    my_item = (
        await session.execute(
            select(Item).where(
                Item.restaurant_id == restaurant_id, Item.sku == listed_item.sku
            )
        )
    ).scalar_one_or_none()
    my_usage = rates.get(my_item.id, Decimal(0)) if my_item else Decimal(0)
    on_shelf = mine.qty if mine else Decimal(0)

    # ⚠️ COUNT WHAT WE HAVE ALREADY COMMITTED TO.
    #
    # A big lot is split into parcels, each auctioned separately. Every parcel
    # is judged against the same stock snapshot — so without this, the keenest
    # kitchen bids on ALL of them, wins ALL of them, and ends up with exactly
    # the over-supply parcels exist to prevent, while nobody else gets any.
    #
    # Treating live bids as stock we already hold makes `days_of_cover` climb
    # with each parcel, so the agent's own max_days_of_cover rule stops it.
    # No new rule for agents — it just lets their existing rule see the truth.
    committed = await _committed_qty(session, restaurant_id, listed_item.sku)
    my_stock = on_shelf + committed
    my_cover = (my_stock / my_usage) if my_usage > 0 else None

    # How long the LISTED food has, which is the SELLER's stock — not ours.
    # Using our own expiry here made every agent value the lot identically and
    # bid the same number, because `worth` collapsed onto the reserve.
    seller_positions = {
        p.sku: p
        for p in await brain_store.current_stock(session, listing.restaurant_id)
    }
    seller_pos = seller_positions.get(listed_item.sku)
    listing_life = (
        Decimal((seller_pos.earliest_expiry - today).days)
        if seller_pos and seller_pos.earliest_expiry
        else None
    )

    # --- price: Python decides the number, never the model -------------
    personality = personality_for(str(restaurant_id))
    prices = default_reference_prices()
    proposed = bid_price_minor(
        kind=listing.kind,
        sku=listed_item.sku,
        qty=listing.qty,
        reserve_minor=listing.reserve_minor,
        days_of_life=listing_life,
        eagerness=personality.eagerness,
        prices=prices,
    )
    unit_price = prices.get(listed_item.sku)
    reference_total = (
        int(Decimal(unit_price) * listing.qty) if unit_price is not None else None
    )

    ctx = AgentContext(
        restaurant_id=str(restaurant_id),
        restaurant_name=restaurant.name,
        listing_id=str(listing_id),
        kind=listing.kind,
        item_sku=listed_item.sku,
        item_name=listed_item.name,
        qty=listing.qty,
        unit=listing.unit,
        my_stock_qty=my_stock,
        my_days_of_cover=my_cover,
        my_avg_daily_usage=my_usage,
        my_committed_qty=committed,
        my_reorder_lead_time_days=Decimal(
            my_item.reorder_lead_time_days if my_item else 3
        ),
        # The same floor `_decide_shortage` uses, so a model sees the policy
        # the rules would apply rather than inventing its own.
        my_sell_floor_days=Decimal(my_item.reorder_lead_time_days if my_item else 3)
        * personality.sell_floor_multiple,
        listing_days_of_life=listing_life,
        proposed_bid_minor=proposed,
        reference_price_minor=reference_total,
        currency=listing.currency,
        note=note,
    )

    # --- deliberate ----------------------------------------------------
    #
    # Traced, when LangSmith is configured. The context manager is empty and
    # free when it is not, and a tracing failure yields run_id=None rather
    # than raising — a trace must never cost a trade.
    with trace(
        "deliberate",
        restaurant=ctx.restaurant_name,
        listing_id=ctx.listing_id,
        item=ctx.item_sku,
        kind=ctx.kind,
    ) as span:
        decision = await deliberator.decide(ctx)
    run_id = span["run_id"]

    # --- act -----------------------------------------------------------
    bid_id: uuid.UUID | None = None
    if decision.act is Act.BID and proposed is not None:
        # ---- P8-03: above the owner's limit, a HUMAN decides -----------
        #
        # The agent has already made up its mind. This is not a second
        # opinion — it is the owner's money, and their threshold says they
        # want a say. If the phone does not answer in time the approval
        # expires and the agent abstains, so a silent phone costs one bid,
        # never the market.
        # ---- Onboarding step 4: shadow mode ---------------------------
        #
        # The agent has decided. In shadow mode it stops here — the decision
        # is recorded in full, with its reasoning, and no bid is placed. That
        # record IS the product: "yesterday your agent would have sold 12kg of
        # paneer for ₹2,068 instead of binning it."
        #
        # Checked BEFORE the approval gate on purpose. A kitchen that is only
        # watching must never text its owner asking to spend money.
        if restaurant.shadow_mode:
            decision = Decision(
                act=Act.ABSTAIN,
                reasoning=f"{decision.reasoning} (watching only — would have bid)",
                confidence=decision.confidence,
                model=decision.model,
                tags=(*decision.tags, "shadow_mode", "would_have_bid"),
            )
            await _record(session, ctx, decision, deliberator, None, proposed, run_id)
            return AgentTurn(
                restaurant_id=restaurant_id,
                listing_id=listing_id,
                decision=decision,
                bid_id=None,
                bid_price_minor=None,
            )

        gate = await _human_gate(
            session,
            restaurant_id=restaurant_id,
            listing_id=listing_id,
            amount_minor=proposed,
            currency=listing.currency,
        )
        if gate is not None:
            decision = Decision(
                act=Act.ABSTAIN,
                reasoning=f"{decision.reasoning} ({gate})",
                confidence=decision.confidence,
                model=decision.model,
                tags=(*decision.tags, "awaiting_owner"),
            )
            await _record(session, ctx, decision, deliberator, None, proposed, run_id)
            return AgentTurn(
                restaurant_id=restaurant_id,
                listing_id=listing_id,
                decision=decision,
                bid_id=None,
                bid_price_minor=None,
            )
        try:
            bid = await exchange_service.place_bid(
                session,
                redis,
                listing_id=listing_id,
                restaurant_id=restaurant_id,
                price_minor=proposed,
                currency=listing.currency,
                qty=listing.qty,
                now=now,
            )
            bid_id = bid.id
        except exchange_service.BidRejected as exc:
            # The exchange refused it. Record WHY — a silently dropped bid is
            # the hardest thing to debug mid-demo.
            decision = Decision(
                act=Act.ABSTAIN,
                reasoning=f"{decision.reasoning} (exchange refused: {exc.reason})",
                confidence=decision.confidence,
                model=decision.model,
                tags=(*decision.tags, "exchange_rejected", str(exc.rejection)),
            )

    # --- record --------------------------------------------------------
    await _record(session, ctx, decision, deliberator, bid_id, proposed, run_id)

    return AgentTurn(
        restaurant_id=restaurant_id,
        listing_id=listing_id,
        decision=decision,
        bid_id=bid_id,
        bid_price_minor=proposed if bid_id else None,
    )


async def _human_gate(
    session: AsyncSession,
    *,
    restaurant_id: uuid.UUID,
    listing_id: uuid.UUID,
    amount_minor: int,
    currency: str,
) -> str | None:
    """None means "go ahead". A string means "not yet, and here is why".

    Below the owner's threshold this returns None immediately and costs one
    cheap query — the overwhelming majority of trades never touch a phone.
    """
    from app import approvals
    from app.notify import contact_for

    if not await approvals.needs_approval(
        session, restaurant_id=restaurant_id, amount_minor=amount_minor
    ):
        return None

    # NO PHONE LINKED -> NO GATE.
    #
    # A threshold only means something if there is somebody to ask. With no
    # contact, blocking would freeze every trade above ₹1,000 behind a person
    # who does not exist, and the market would simply stop — the exact hung
    # demo this project cannot afford. Unlinked kitchens stay fully
    # autonomous, which is how they behaved before Linq existed.
    if await contact_for(session, restaurant_id) is None:
        log.info(
            "agent.no_owner_to_ask",
            restaurant_id=str(restaurant_id),
            amount_minor=amount_minor,
        )
        return None

    existing = await approvals.decision_for(
        session, listing_id=listing_id, restaurant_id=restaurant_id
    )
    if existing is not None:
        if existing.status == approvals.APPROVED:
            return None
        if existing.status == approvals.REJECTED:
            return "the owner said no"
        if existing.status == approvals.EXPIRED:
            return "asked the owner, no answer in time"
        return "waiting for the owner to approve"

    # ⚠️ ONE QUESTION AT A TIME. A PHONE IS NOT A LOG.
    #
    # A tick looks at every open auction, so four auctions a kitchen wants to
    # buy into means four texts landing in the same second — and the owner has
    # no way to tell which one a "YES" answers. On 2 Aug that arrived as four
    # identical "buy 5kg of Paneer?" messages every half minute.
    #
    # A person can hold one question at a time, so we ask one at a time. The
    # other auctions are not refused, only left alone; once this one is
    # answered the next tick picks up whatever is still open.
    pending = await approvals.pending_for(session, restaurant_id=restaurant_id)
    if pending is not None:
        log.info(
            "agent.owner_already_asked",
            restaurant_id=str(restaurant_id),
            waiting_on=str(pending.listing_id),
            skipped=str(listing_id),
        )
        return "already waiting on the owner for another trade"

    what = await approvals.describe(session, listing_id)
    row = await approvals.ask(
        session,
        listing_id=listing_id,
        restaurant_id=restaurant_id,
        amount_minor=amount_minor,
        currency=currency,
        what=what,
    )
    if row.status == approvals.EXPIRED:
        return "nobody to ask — no phone is linked to this kitchen"
    return "waiting for the owner to approve"


async def _record(
    session: AsyncSession,
    ctx: AgentContext,
    decision: Decision,
    deliberator: Deliberator,
    bid_id: uuid.UUID | None,
    proposed: int | None,
    langsmith_run_id: str | None = None,
) -> None:
    session.add(
        AgentDecision(
            restaurant_id=uuid.UUID(ctx.restaurant_id),
            listing_id=uuid.UUID(ctx.listing_id),
            node="deliberate",
            input_jsonb={
                "kind": ctx.kind,
                "item_sku": ctx.item_sku,
                "qty": str(ctx.qty),
                "my_stock_qty": str(ctx.my_stock_qty),
                "my_days_of_cover": (
                    str(ctx.my_days_of_cover) if ctx.my_days_of_cover else None
                ),
                "listing_days_of_life": (
                    str(ctx.listing_days_of_life) if ctx.listing_days_of_life else None
                ),
                "proposed_bid_minor": proposed,
                "reference_price_minor": ctx.reference_price_minor,
                "note": ctx.safe_note(),
            },
            reasoning=decision.reasoning,
            output_jsonb={
                "act": str(decision.act),
                "confidence": decision.confidence,
                "tags": list(decision.tags),
                "bid_id": str(bid_id) if bid_id else None,
                "bid_price_minor": proposed if bid_id else None,
                "deliberator": deliberator.name,
                "model": decision.model,
            },
            # P5-04. Populated only when LANGSMITH_API_KEY is set; the column
            # has existed since the first migration and was never written to.
            langsmith_run_id=langsmith_run_id,
        )
    )
    await session.flush()


async def run_market_round(
    session: AsyncSession,
    redis: aioredis.Redis,
    deliberator: Deliberator,
    *,
    listing_id: uuid.UUID,
    note: str = "",
    today: date | None = None,
    now: datetime | None = None,
    restaurant_ids: list[uuid.UUID] | None = None,
    wait_for_lock: bool = False,
) -> list[AgentTurn]:
    """Every restaurant that cooks with this ingredient considers the listing.

    `restaurant_ids` narrows the field further. Without it this used to pick up
    EVERY restaurant in the database — one stray row and the market silently
    grew.

    ⚠️ A KITCHEN IS ONLY ASKED ABOUT AN INGREDIENT IT ACTUALLY COOKS WITH.

    It used to ask everyone. That was fine with six seeded kitchens and wrong
    the moment real people started signing up: someone who registers and never
    finishes setup has no ingredients at all, so the only answer their agent
    can give is "no". They still appeared by name in every judge-mode result,
    and every one of those pointless questions costs a model call. A hundred
    abandoned signups would mean a hundred wasted calls per auction, for ever.

    ⚠️ THE RULE IS "COOKS WITH IT", NOT "HAS SOME RIGHT NOW", and the
    difference matters in both directions:

        SHORTAGE   someone wants to BUY. Sellers answer, and a seller with an
                   empty shelf genuinely has nothing to offer today.
        SURPLUS    someone wants to SELL. BUYERS answer — and a buyer with an
                   empty shelf is the best customer there is.

    Filtering on stock would therefore be exactly backwards for half the
    market. Filtering on the ingredient being on their books is right for
    both: a kitchen that has never cooked with paneer should neither buy it
    nor sell it. Whether there is any on the shelf today is a judgement for
    the agent, and "we have none to spare" is a refusal worth showing.
    """
    # ⚠️ ONE MARKET ROUND AT A TIME, ANYWHERE, OR POSTGRES DEADLOCKS.
    #
    # Two things call this: the brain worker, which loops over EVERY open
    # auction on its tick, and the judge endpoint, which runs a round inline so
    # the browser can show the decisions. A round holds its transaction open
    # for as long as the agents take to think — half a minute of real model
    # calls — and writes bids and decisions for whichever kitchens are
    # eligible. Two of them touching the same kitchens in different orders is a
    # textbook deadlock: `DeadlockDetectedError`, a 500 from the ask screen,
    # and a transaction so poisoned that every later query in the request
    # failed too.
    #
    # ⚠️ THE LOCK IS GLOBAL, NOT PER LISTING. Per listing was the obvious first
    # answer and it did not work — the contention is across DIFFERENT listings
    # that happen to involve the same restaurants, through the foreign keys
    # every bid and decision takes. Locking the listing leaves exactly the
    # collision that was causing this.
    #
    # WAITING vs SKIPPING depends on who is asking:
    #   judge request  waits. Somebody is sitting in front of the screen and a
    #                  round with no decisions in it is a blank page.
    #   brain worker   skips. It runs every 30 seconds anyway, so the next tick
    #                  picks up whatever it missed, and queueing ticks behind
    #                  each other only builds a backlog.
    #
    # Transaction-scoped, so it releases on commit or rollback with nothing to
    # clean up.
    lock_sql = (
        "SELECT pg_advisory_xact_lock(:k)"
        if wait_for_lock
        else "SELECT pg_try_advisory_xact_lock(:k)"
    )
    got_lock = (await session.execute(text(lock_sql), {"k": _ROUND_LOCK})).scalar()
    if not wait_for_lock and not got_lock:
        log.info("agents.round_already_running", listing_id=str(listing_id))
        return []

    listing = await session.get(Listing, listing_id)
    if listing is None:
        return []

    listed_item = await session.get(Item, listing.item_id)
    if listed_item is None:
        return []

    stmt = (
        select(Restaurant)
        .join(Item, Item.restaurant_id == Restaurant.id)
        .where(
            Restaurant.id != listing.restaurant_id,
            Item.sku == listed_item.sku,
        )
        .distinct()
    )
    if restaurant_ids is not None:
        stmt = stmt.where(Restaurant.id.in_(restaurant_ids))
    candidates = (await session.execute(stmt)).scalars().all()

    # ⚠️ AND ONLY KITCHENS CLOSE ENOUGH TO ACTUALLY MAKE THE JOURNEY.
    #
    # Somebody has to drive the food. Asking an agent 200km away costs a model
    # call to be told what a subtraction already knew.
    #
    # ⚠️ WHICH SIDE IS WHICH DEPENDS ON THE AUCTION, and getting it backwards
    # would apply the wrong kitchen's radius:
    #
    #     SURPLUS    the poster is SELLING, so each candidate is a BUYER
    #     SHORTAGE   the poster is BUYING,  so each candidate is a SELLER
    #
    # This is a filter, not the rule. `validate_bid` refuses a far-away bid
    # outright — someone holding an API key can always call the exchange
    # directly, and a market that only politely declines to ask is not
    # radius-limited.
    poster = await session.get(Restaurant, listing.restaurant_id)
    poster_sells = ListingKind(listing.kind) is ListingKind.SURPLUS

    # ⚠️ AND NOT ANYONE WHO HAS ALREADY SAID YES.
    #
    # `tick_once` re-runs a round over EVERY open auction on every tick, which
    # is right — an agent that lost one parcel should get a look at the next.
    # But applied to the SAME listing it asks a kitchen that has already bid
    # to decide all over again, every ten seconds until the auction closes.
    #
    # Two things go wrong. It burns a model call per kitchen per tick, so a
    # thirty-second auction costs three times what it should. And the second
    # answer is recorded next to the first, so `agent_decisions` shows a
    # kitchen bidding and then apparently changing its mind — Cafe Alpha
    # "we have enough stock to spare" sitting directly above an abstain, on
    # the same listing. That reads as a broken agent to anyone looking.
    #
    # A live bid IS the decision. Leave it standing. If it is superseded or
    # the auction reopens, the kitchen is a candidate again.
    already_bidding = set(
        (
            await session.execute(
                select(Bid.restaurant_id).where(
                    Bid.listing_id == listing_id, Bid.status == "live"
                )
            )
        )
        .scalars()
        .all()
    )

    ids: list[uuid.UUID] = []
    for r in candidates:
        if r.id in already_bidding:
            continue
        # Named rather than nested, because a clever one-liner here would put
        # the buyer's radius on the seller and nobody would ever spot it.
        if poster_sells:
            seller, buyer = poster, r
        else:
            seller, buyer = r, poster

        allowed, _, _ = within_reach(
            seller=point_for(seller.lat, seller.lng) if seller else None,
            buyer=point_for(buyer.lat, buyer.lng) if buyer else None,
            seller_deliver_radius_m=(
                seller.deliver_radius_m if seller else r.deliver_radius_m
            ),
            buyer_accept_radius_m=(
                buyer.accept_radius_m if buyer else r.accept_radius_m
            ),
            days_of_life=listed_item.shelf_life_days,
        )
        if allowed:
            ids.append(r.id)

    turns: list[AgentTurn] = []
    for rid in ids:
        try:
            turn = await consider_listing(
                session,
                redis,
                deliberator,
                restaurant_id=rid,
                listing_id=listing_id,
                note=note,
                today=today,
                now=now,
            )
        except Exception:
            # One agent failing must never stop the market. Five working
            # kitchens beat none.
            log.exception("agent.turn_failed", restaurant_id=str(rid))
            continue
        if turn is not None:
            turns.append(turn)

    log.info(
        "agents.round_complete",
        listing_id=str(listing_id),
        considered=len(turns),
        bids=sum(1 for t in turns if t.bid),
    )
    return turns


def make_listing_handler(
    session_factory,
    redis: aioredis.Redis,
    deliberator: Deliberator,
    *,
    restaurant_id: uuid.UUID,
):
    """A bus handler for one restaurant's consumer group."""

    async def handler(envelope: Envelope) -> None:
        if envelope.event_type != EventType.LISTING_PUBLISHED:
            return
        listing_id = uuid.UUID(envelope.payload["listing_id"])
        async with session_factory() as session:
            await consider_listing(
                session,
                redis,
                deliberator,
                restaurant_id=restaurant_id,
                listing_id=listing_id,
            )
            await session.commit()

    return handler


def group_for(restaurant_id: uuid.UUID) -> str:
    """One consumer group per restaurant, so every agent sees every listing."""
    return f"agent:{restaurant_id}"


__all__ = [
    "AgentTurn",
    "ListingKind",
    "consider_listing",
    "group_for",
    "make_listing_handler",
    "run_market_round",
]


async def _committed_qty(
    session: AsyncSession, restaurant_id: uuid.UUID, item_sku: str
) -> Decimal:
    """Quantity of this item we are already on the hook for.

    Counts BOTH:
      - live bids on open auctions      (might win it)
      - WON bids not yet delivered      (definitely getting it)

    The second case was missed at first, and it mattered: parcels of one lot
    are auctioned in sequence, so by the time parcel 2 opens, parcel 1 has
    CLOSED and its bid is `won`, not `live`. Counting only live bids meant the
    keenest kitchen looked empty-handed each time and won all six parcels —
    exactly the over-supply parcels exist to prevent.
    """
    from sqlalchemy import func

    from app.models import Bid

    total = (
        await session.execute(
            select(func.coalesce(func.sum(Bid.qty), 0))
            .join(Listing, Listing.id == Bid.listing_id)
            .join(Item, Item.id == Listing.item_id)
            .where(
                Bid.restaurant_id == restaurant_id,
                Bid.status.in_(("live", "won")),
                Listing.status.in_(("open", "closed")),
                Item.sku == item_sku,
            )
        )
    ).scalar_one()
    return Decimal(str(total or 0))
