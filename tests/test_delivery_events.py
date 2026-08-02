"""A delivery has to show up on the market feed. None of it did.

`DeliveryEnroute`, `DeliveryConfirmed` and `SettlementCharged` were defined in
`app/bus/events.py`, exported, and never published by anything. So the live
market screen — which is the whole demo — showed auctions opening and bids
landing, and then went silent at exactly the moment the product does the thing
it exists to do: move money when food arrives.

The visible symptom was a permanent "₹0.00 settled on screen". Not a stale
figure, not a slow one: the screen adds up charge events, and no charge event
has ever been sent.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.bus import STREAM, EventType
from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.main import app
from app.security.apikeys import issue_api_key

D = Decimal


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def trade(db_session, redis, seeded):
    """A won auction, with the stream emptied so only what follows is counted."""
    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=1,
    )
    await exchange_service.place_bid(
        db_session,
        redis,
        listing_id=listing.id,
        restaurant_id=seeded["buyer"].id,
        price_minor=140_000,
        currency="INR",
        qty=seeded["qty"],
    )
    await exchange_service.close_listing(db_session, redis, listing_id=listing.id)

    seller_key = await issue_api_key(db_session, restaurant_id=seeded["seller"].id)
    buyer_key = await issue_api_key(db_session, restaurant_id=seeded["buyer"].id)
    await db_session.flush()
    await redis.delete(STREAM)

    return {
        "listing_id": str(listing.id),
        "seller": {"X-API-Key": seller_key},
        "buyer": {"X-API-Key": buyer_key},
    }


def _field(fields: dict, name: str):
    raw = fields.get(name.encode()) or fields.get(name)
    return raw.decode() if isinstance(raw, bytes) else raw


async def published(redis) -> list[str]:
    """Event types on the stream, oldest first."""
    return [_field(fields, "type") for _id, fields in await redis.xrange(STREAM)]


async def payload(redis, event_type: str) -> dict:
    for _id, fields in await redis.xrange(STREAM):
        if _field(fields, "type") == event_type:
            return json.loads(_field(fields, "data"))
    raise AssertionError(f"{event_type} was never published")


async def test_setting_off_reaches_the_feed(client, redis, trade):
    await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )

    assert str(EventType.DELIVERY_ENROUTE) in await published(redis)


async def test_what_turned_up_reaches_the_feed(client, redis, trade):
    code = (
        await client.get(
            f"/fulfilment/{trade['listing_id']}/code", headers=trade["buyer"]
        )
    ).json()["code"]
    await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/verify",
        headers=trade["seller"],
        json={"code": code},
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )

    body = await payload(redis, str(EventType.DELIVERY_CONFIRMED))
    assert body["outcome"] == "accepted"
    assert Decimal(str(body["accepted_qty"])) == D("15")


async def test_the_money_reaches_the_feed(client, redis, trade):
    """THE ONE THAT MATTERS. "₹0.00 settled on screen" was this, every time."""
    code = (
        await client.get(
            f"/fulfilment/{trade['listing_id']}/code", headers=trade["buyer"]
        )
    ).json()["code"]
    await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/verify",
        headers=trade["seller"],
        json={"code": code},
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/charge", headers=trade["seller"]
    )
    assert r.status_code == 200, r.text

    body = await payload(redis, str(EventType.SETTLEMENT_CHARGED))
    assert body["amount_minor"] > 0
    assert body["currency"] == "INR"


async def test_publishing_never_breaks_a_delivery(client, redis, trade, monkeypatch):
    """⚠️ A FEED IS A NICETY. THE TRADE IS NOT.

    Same rule as the text messages: if Redis is down, the delivery still
    completes and the screen still works. Nothing here may raise into the
    money path.
    """
    import app.api.fulfilment as f

    async def boom(*_a, **_k):
        raise RuntimeError("redis is on fire")

    monkeypatch.setattr(f, "publish", boom)

    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )
    assert r.status_code == 200, "a broken feed stopped a real delivery"


# ==========================================================================
# The total on the market screen
# ==========================================================================
#
# ⚠️ "SETTLED ON SCREEN" WAS A SESSION COUNTER AND READ AS A FACT.
#
# It summed only the charge events that arrived while that browser tab happened
# to be open, and the feed replays a fixed window of recent history. The brain
# opens auctions every thirty seconds, so within minutes that window is all
# auction churn and every delivery has scrolled out of it. Money had genuinely
# moved — four charges on the stream, real rows in the ledger — and the screen
# still said ₹0.00. A number that is only true if you were watching at the
# right moment is not a number worth showing.


async def test_the_settled_total_counts_money_that_actually_moved(client, redis, trade):
    before = (await client.get("/exchange/settled")).json()

    code = (
        await client.get(
            f"/fulfilment/{trade['listing_id']}/code", headers=trade["buyer"]
        )
    ).json()["code"]
    await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/verify",
        headers=trade["seller"],
        json={"code": code},
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )
    await client.post(
        f"/fulfilment/{trade['listing_id']}/charge", headers=trade["seller"]
    )

    after = (await client.get("/exchange/settled")).json()

    assert after["total_minor"] > before["total_minor"]
    assert after["charges"] == before["charges"] + 1
    assert after["currency"] == "INR"


async def test_a_failed_charge_is_not_counted_as_settled(client, db_session, trade):
    """Only money that MOVED. A charge row that exists is not a payment — the
    whole reason `status` is on that table (see the Charge docstring)."""
    import uuid as _uuid

    from app.models import Charge, Delivery

    delivery = Delivery(listing_id=_uuid.UUID(trade["listing_id"]))
    db_session.add(delivery)
    await db_session.flush()

    before = (await client.get("/exchange/settled")).json()
    db_session.add(
        Charge(
            listing_id=_uuid.UUID(trade["listing_id"]),
            delivery_confirmation_id=delivery.id,
            amount_minor=999_999,
            currency="INR",
            status="failed",
            prava_idempotency_key=f"test:failed:{_uuid.uuid4()}",
        )
    )
    await db_session.flush()

    after = (await client.get("/exchange/settled")).json()

    assert after["total_minor"] == before["total_minor"]
