"""`make seed` — a market with a past.

`docs/04-DEMO.md` rule zero: "a market with a past is a completely different
object to a judge than one that starts when you click a button."

Creates six kitchens, ninety days of trading history, current stock with real
expiry dates, and one lot deliberately about to spoil so the brain has
something to find.

⚠️ THE HISTORY IS GENERATED LOCALLY, AND THE WRITE-UP MUST SAY SO.
Square's sandbox catalogues are EMPTY and it timestamps orders server-side, so
a 90-day backfill cannot come from Square. Generating it is the honest option;
claiming Square provided it is not.

⚠️ LOT SIZES ARE CHOSEN SO THE MARKET CAN CLEAR.
A kitchen using 6kg a day cannot absorb 30kg of food that dies tomorrow, and
every agent will correctly refuse it — a dead auction that looks like a bug.
See the LOT SIZE section of docs/05-RISKS.md. Idempotent: run it again five
minutes before recording and you get the same known-good market.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import structlog
from sqlalchemy import delete, select

from app.brain import store as brain_store
from app.brain.recipes import default_recipe_book
from app.bus import STREAM, make_redis
from app.clients.inventory import Order, OrderLine
from app.config import get_settings
from app.db import get_engine, session_scope
from app.exchange import timers
from app.logging import configure_logging
from app.models import (
    AgentDecision,
    Bid,
    Charge,
    Delivery,
    DeliveryCode,
    Item,
    LedgerEntry,
    Listing,
    Mandate,
    OrderRaw,
    ReferencePrice,
    Restaurant,
    Signal,
    StockSnapshot,
    UsageDaily,
)
from app.security.apikeys import issue_api_key

DEMO_KEYS_FILE = Path(__file__).resolve().parents[1] / "seeds" / "demo-keys.local.json"

log = structlog.get_logger("app.seed")


WEB_ENV_FILE = Path(__file__).resolve().parents[1] / "web" / ".env.local"


def _write_demo_keys(keys: dict[str, str]) -> None:
    """Plaintext API keys for the handover page. Hashed in the database and
    unrecoverable afterwards, so this file is the only copy. Gitignored via
    `*.local.json`. Sync on purpose — it runs in a thread."""
    DEMO_KEYS_FILE.write_text(json.dumps(keys, indent=2))


def _refresh_web_key(keys: dict[str, str]) -> None:
    """Point the website at a key that still exists.

    ⚠️ SEEDING INVALIDATES EVERY OLD KEY. They are hashed, the old rows are
    wiped, and `web/.env.local` keeps whatever it had — so the website carries
    on sending a key nothing recognises and every call comes back 401. It cost
    real debugging time: `/handover` reported "a valid X-API-Key header is
    required" while the API was perfectly healthy.

    The keys and this file are generated together, so they are written
    together. Only ever rewrites the one line, and only if the file exists —
    a deployment has no `.env.local` and must not have one created.
    """
    key = keys.get("Judge's Cafe") or next(iter(keys.values()), None)
    if key is None or not WEB_ENV_FILE.exists():
        return
    text = WEB_ENV_FILE.read_text()
    if "STOCKPOT_API_KEY=" not in text:
        return
    WEB_ENV_FILE.write_text(
        re.sub(r"^STOCKPOT_API_KEY=.*$", f"STOCKPOT_API_KEY={key}", text, flags=re.M)
    )
    log.info("seed.web_key_refreshed", file=str(WEB_ENV_FILE))


D = Decimal
HISTORY_DAYS = 90

# Judge's Café is first — judge mode looks it up BY NAME.
KITCHENS: list[tuple[str, int]] = [
    ("Judge's Cafe", 40),
    ("Cafe Alpha", 44),
    ("Cafe Bravo", 36),
    ("Cafe Charlie", 48),
    ("Cafe Delta", 32),
    ("Cafe Echo", 40),
]

# Everyone stocks these, so any of them can be asked for in judge mode.
STOCKED = ("paneer", "butter", "tomato", "onion", "cream", "garlic", "chicken")


async def wipe(session) -> None:
    """Clear the demo market. Order matters — children before parents.

    ⚠️ `listings.winner_bid_id` points at `bids`, and `bids.listing_id` points
    back at `listings`. A circular reference, so no delete order works on its
    own: release the winner pointers FIRST.

    This only bites once an auction has actually been WON, which is why
    seeding worked for days and then failed the moment a real winner existed.
    """
    from sqlalchemy import update

    await session.execute(update(Listing).values(winner_bid_id=None))
    await session.flush()

    for table in (
        AgentDecision,
        LedgerEntry,
        Charge,
        Delivery,
        DeliveryCode,
        Mandate,
        Bid,
        Listing,
        Signal,
        UsageDaily,
        OrderRaw,
        StockSnapshot,
        ReferencePrice,
        Item,
        Restaurant,
    ):
        await session.execute(delete(table))
    await session.flush()
    log.info("seed.wiped")


async def wipe_redis() -> None:
    """Clear the timer wheel and the event stream.

    Wiping Postgres alone leaves auction deadlines pointing at listings that
    no longer exist, so the scheduler pops them, fails to find them, and logs
    an error on every tick forever. It also leaves the dashboard replaying
    events from the previous take.
    """
    redis = make_redis()
    try:
        await redis.delete(timers.AUCTION_CLOSE, timers.DELIVERY_TIMEOUT, STREAM)
        log.info("seed.redis_cleared")
    finally:
        await redis.aclose()


# ⚠️ CAFE ECHO IS 127km AWAY ON PURPOSE.
#
# Five kitchens across Bengaluru, and one in Mysore. Without a kitchen that is
# genuinely out of reach, the distance rules are only ever tested and never
# SEEN — and a rule nobody can watch working is one a judge has to take on
# trust. Ask judge mode for paneer and Echo is not even in the list.
#
# Real coordinates for real places, so the distances on screen are checkable
# against any map.
LOCATIONS: dict[str, tuple[float, float]] = {
    "Judge's Cafe": (12.9716, 77.5946),  # MG Road
    "Cafe Alpha": (12.9352, 77.6245),  # Koramangala, ~5.2km
    "Cafe Bravo": (12.9784, 77.6408),  # Indiranagar, ~5.1km
    "Cafe Charlie": (12.9698, 77.7500),  # Whitefield, ~16.8km
    "Cafe Delta": (12.9141, 77.6101),  # Jayanagar, ~6.6km
    "Cafe Echo": (12.2958, 76.6394),  # Mysore, ~128km — the one out of reach
}


async def seed(*, today: date | None = None) -> dict:
    today = today or datetime.now(UTC).date()
    book = default_recipe_book()

    await wipe_redis()

    async with session_scope() as session:
        await wipe(session)

        keys: dict[str, str] = {}
        made: list[Restaurant] = []

        for name, dishes_per_day in KITCHENS:
            lat, lng = LOCATIONS.get(name, (None, None))
            r = Restaurant(
                name=name,
                lat=Decimal(str(lat)) if lat is not None else None,
                lng=Decimal(str(lng)) if lng is not None else None,
                # Roomy enough that five of the six can trade freely, and not
                # roomy enough to reach Mysore.
                deliver_radius_m=25_000,
                accept_radius_m=25_000,
            )
            session.add(r)
            await session.flush()
            made.append(r)

            keys[name] = await issue_api_key(session, restaurant_id=r.id) or ""

            for sku in STOCKED:
                session.add(
                    Item(
                        restaurant_id=r.id,
                        sku=sku,
                        name=sku.replace("_", " ").title(),
                        unit=book.units[sku],
                        shelf_life_days=book.shelf_life_days[sku],
                        # Lead time must be SHORTER than shelf life, or the
                        # item is permanently "short": you can never hold
                        # enough to cover the reorder wait without it spoiling.
                        # Seeding everything at 3 days made 2-day chicken
                        # generate a shortage signal for all six kitchens,
                        # forever, with nobody able to sell. Perishables are
                        # simply delivered more often — that is why fresh
                        # chicken arrives daily and rice arrives weekly.
                        reorder_lead_time_days=max(
                            1, min(3, (book.shelf_life_days[sku] or 4) - 1)
                        ),
                    )
                )
            await session.flush()

            # --- 90 days of trading ------------------------------------
            orders = []
            for n in range(1, HISTORY_DAYS + 1):
                day = today - timedelta(days=n)
                # Weekends busier — a flat line looks synthetic on a chart.
                volume = dishes_per_day + (12 if day.weekday() >= 5 else 0)
                orders.append(
                    Order(
                        provider_order_id=f"{r.id}-pbm-{n}",
                        occurred_at=datetime.combine(
                            day, datetime.min.time(), tzinfo=UTC
                        ),
                        lines=[
                            OrderLine(dish_sku="PANEER_BUTTER_MASALA", qty=D(volume)),
                            OrderLine(dish_sku="BUTTER_CHICKEN", qty=D(volume) / D(2)),
                        ],
                        # LABELLED. Square's `closed_at` is read-only — it
                        # rejects any attempt to set it — so historical sales
                        # cannot be created there and this history is ours.
                        # `GET /data-sources` counts these separately from
                        # real ones, and the write-up must say so too.
                        raw={
                            "source": "generated",
                            "generator": "app.seed",
                            "reason": (
                                "Square cannot backdate: closed_at is "
                                "read-only and calculated server-side"
                            ),
                        },
                    )
                )
            await brain_store.store_orders(session, r.id, orders)
            await brain_store.rebuild_usage(
                session,
                r.id,
                book=book,
                since=datetime.combine(
                    today - timedelta(days=HISTORY_DAYS + 1),
                    datetime.min.time(),
                    tzinfo=UTC,
                ),
            )

        await session.flush()

        # --- current stock --------------------------------------------
        # Sized against real usage so the market can actually clear.
        rates = {}
        for r in made:
            rates[r.id] = await brain_store.usage_rates(session, r.id, today=today)

        for r in made:
            items = (
                (await session.execute(select(Item).where(Item.restaurant_id == r.id)))
                .scalars()
                .all()
            )
            for item in items:
                usage = rates[r.id].get(item.id, D("1"))
                if r.name == "Cafe Alpha" and item.sku == "paneer":
                    # THE DEMO LOT, and the ONLY deliberate surplus.
                    # Nine days of stock that dies in two — a genuine
                    # over-order, big enough to need splitting into parcels.
                    qty = (usage * D("9")).quantize(D("0.001"))
                    expires = today + timedelta(days=2)
                elif r.name == "Judge's Cafe" and item.sku == "paneer":
                    # The judge is nearly out, so a shortage is believable.
                    qty = (usage * D("0.5")).quantize(D("0.001"))
                    expires = today + timedelta(days=4)
                else:
                    # Everyone else is WELL RUN: enough to trade with, never
                    # more days of stock than the food actually lasts.
                    #
                    # Getting this wrong flooded the market. Five days of
                    # 2-day chicken put all six kitchens in surplus at once,
                    # produced 18 auctions, and 13 expired unsold — which
                    # reads as a broken market even though every agent was
                    # right to refuse. One seller and one buyer tells the
                    # story; six sellers tells nothing.
                    shelf = D(item.shelf_life_days or 6)
                    days = min(D("4"), max(D("1"), shelf - D("1")))
                    qty = (usage * days).quantize(D("0.001"))
                    expires = today + timedelta(days=int(shelf))
                if qty <= 0:
                    continue
                session.add(
                    StockSnapshot(
                        restaurant_id=r.id,
                        item_id=item.id,
                        qty=qty,
                        expires_on=expires,
                        taken_at=datetime.now(UTC),
                    )
                )
        await session.flush()

        counts = {
            "restaurants": len(made),
            "items": len(made) * len(STOCKED),
            "orders": len(made) * HISTORY_DAYS,
        }
        log.info("seed.done", **counts)

        # Write the plaintext keys where the handover page can find them.
        # They are hashed in the database and unrecoverable, so this file is
        # the only copy. `*.local.json` is gitignored.
        await asyncio.to_thread(_write_demo_keys, keys)
        await asyncio.to_thread(_refresh_web_key, keys)
        log.info("seed.keys_written", path=str(DEMO_KEYS_FILE))

        return {"counts": counts, "api_keys": keys}


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=False)
    try:
        result = await seed()
    finally:
        await get_engine().dispose()

    print("\n  Market seeded.\n")
    for name, key in result["api_keys"].items():
        print(f"    {name:<16} {key}")
    print("\n  Now:  make dev   then open http://localhost:8000/")
    print("  Judge mode:      http://localhost:8000/judge\n")


if __name__ == "__main__":
    asyncio.run(main())
