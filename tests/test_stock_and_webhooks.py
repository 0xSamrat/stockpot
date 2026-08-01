"""B6 + B7 — declared ingredient stock, and the Square webhook.

The two properties worth losing sleep over:

  - a stock count REPLACES, so a nervous double-tap does not double the fridge
  - a replayed webhook inserts NOTHING, because Square retries on any non-2xx
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.webhooks import is_signature_valid
from app.clients.inventory.fake import FakeInventorySource
from app.config import get_settings
from app.main import app
from app.models import Item, OrderRaw, Restaurant
from app.security.apikeys import issue_api_key
from app.sync import connect_pos, sync_restaurant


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
async def kitchen(db_session):
    r = Restaurant(name="Stock Test Kitchen")
    db_session.add(r)
    await db_session.flush()
    for sku, unit in (("paneer", "kg"), ("chicken", "kg"), ("cream", "l")):
        db_session.add(Item(restaurant_id=r.id, sku=sku, name=sku.title(), unit=unit))
    key = await issue_api_key(db_session, restaurant_id=r.id)
    await db_session.flush()
    return {"restaurant": r, "headers": {"X-API-Key": key}}


# ==========================================================================
# B6 — declared stock
# ==========================================================================


async def test_an_owner_can_declare_what_is_in_the_walk_in(client, kitchen):
    tomorrow = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()
    r = await client.post(
        "/stock/count",
        headers=kitchen["headers"],
        json={"counts": [{"sku": "paneer", "qty": "12.5", "expires_on": tomorrow}]},
    )
    body = r.json()

    assert r.status_code == 200, body
    assert body["recorded"] == 1
    paneer = next(s for s in body["stock"] if s["sku"] == "paneer")
    assert paneer["qty"] == "12.500"
    assert paneer["days_of_life"] == 1


async def test_counting_twice_replaces_rather_than_adds(client, kitchen):
    """THE one. Somebody taps the button twice before a demo. If 20 then 12
    reads as 32, the kitchen looks like it is drowning in paneer and the brain
    lists a surplus that does not exist."""
    for qty in ("20", "12"):
        await client.post(
            "/stock/count",
            headers=kitchen["headers"],
            json={"counts": [{"sku": "paneer", "qty": qty}]},
        )

    stock = (await client.get("/stock", headers=kitchen["headers"])).json()["stock"]
    paneer = next(s for s in stock if s["sku"] == "paneer")
    assert paneer["qty"] == "12.000", "the second count must replace the first"


async def test_two_lots_of_the_same_item_both_count(client, kitchen):
    """Two deliveries in one fridge is the normal case. The quantities add, and
    the expiry shown is the EARLIER one, because that is what spoils first."""
    today = datetime.now(UTC).date()
    r = await client.post(
        "/stock/count",
        headers=kitchen["headers"],
        json={
            "counts": [
                {
                    "sku": "paneer",
                    "qty": "5",
                    "expires_on": str(today + timedelta(days=9)),
                },
                {
                    "sku": "paneer",
                    "qty": "3",
                    "expires_on": str(today + timedelta(days=2)),
                },
            ]
        },
    )
    paneer = next(s for s in r.json()["stock"] if s["sku"] == "paneer")

    assert paneer["qty"] == "8.000"
    assert paneer["days_of_life"] == 2


async def test_an_unknown_sku_is_named_not_swallowed(client, kitchen):
    """Silently ignoring it means a kitchen believes it declared its stock and
    never finds out why nothing was listed."""
    r = await client.post(
        "/stock/count",
        headers=kitchen["headers"],
        json={"counts": [{"sku": "unobtainium", "qty": "5"}]},
    )

    assert r.status_code == 400
    assert "unobtainium" in r.json()["detail"]["unknown"]


async def test_a_stranger_cannot_declare_my_stock(client, kitchen, db_session):
    outsider = Restaurant(name="Nosy Kitchen")
    db_session.add(outsider)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=outsider.id)
    await db_session.flush()

    # Their key is valid, but it writes THEIR stock — and they stock nothing,
    # so paneer is unknown to them.
    r = await client.post(
        "/stock/count",
        headers={"X-API-Key": key},
        json={"counts": [{"sku": "paneer", "qty": "999"}]},
    )
    assert r.status_code == 400

    mine = (await client.get("/stock", headers=kitchen["headers"])).json()["stock"]
    assert all(s["qty"] != "999.000" for s in mine)


async def test_no_key_is_refused(client):
    assert (await client.post("/stock/count", json={"counts": []})).status_code in (
        401,
        422,
    )


# ==========================================================================
# B7 — the webhook
# ==========================================================================


def sign(key: str, url: str, body: bytes) -> str:
    return base64.b64encode(
        hmac.new(key.encode(), url.encode() + body, hashlib.sha256).digest()
    ).decode()


def test_a_correct_signature_verifies():
    body = b'{"type":"order.created"}'
    url = "https://example.test/webhooks/square"
    assert is_signature_valid(
        signature_key="sigkey",
        notification_url=url,
        raw_body=body,
        signature=sign("sigkey", url, body),
    )


def test_a_tampered_body_does_not_verify():
    url = "https://example.test/webhooks/square"
    signature = sign("sigkey", url, b'{"amount":1}')
    assert not is_signature_valid(
        signature_key="sigkey",
        notification_url=url,
        raw_body=b'{"amount":9999}',
        signature=signature,
    )


def test_the_url_is_part_of_the_signature():
    """Square signs url + body. Verifying against the wrong URL — which is what
    happens behind a tunnel — rejects every genuine webhook."""
    body = b'{"type":"order.created"}'
    signature = sign("sigkey", "https://real.test/webhooks/square", body)
    assert not is_signature_valid(
        signature_key="sigkey",
        notification_url="https://other.test/webhooks/square",
        raw_body=body,
        signature=signature,
    )


def test_the_wrong_key_does_not_verify():
    body = b"{}"
    url = "https://example.test/w"
    assert not is_signature_valid(
        signature_key="right-key",
        notification_url=url,
        raw_body=body,
        signature=sign("wrong-key", url, body),
    )


async def test_a_bad_signature_is_rejected(client, kitchen, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "square_webhook_signature_key", "sigkey")

    r = await client.post(
        "/webhooks/square",
        headers={"x-square-hmacsha256-signature": "obviously-wrong"},
        json={"type": "order.created"},
    )
    assert r.status_code == 401


async def test_an_event_for_an_unknown_location_is_accepted_and_ignored(client):
    """200, not 404 — a non-2xx makes Square retry forever for a location we
    will never know about."""
    r = await client.post(
        "/webhooks/square",
        json={
            "type": "order.created",
            "data": {
                "object": {
                    "order_created": {"order_id": "X1", "location_id": "L-NOBODY"}
                }
            },
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ignored"


async def test_an_unrelated_event_is_ignored(client):
    r = await client.post(
        "/webhooks/square", json={"type": "customer.created", "data": {"object": {}}}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ignored"


async def test_replaying_a_webhook_inserts_nothing_the_second_time(
    client, db_session, kitchen
):
    """P2-03's acceptance test. Square retries on any non-2xx, so this happens
    for real, not just in theory."""
    restaurant = kitchen["restaurant"]
    await connect_pos(
        db_session,
        restaurant_id=restaurant.id,
        provider="fake",
        account_id="acct-webhook",
    )
    # Seed the orders the fake will serve, so there is something to fetch.
    await sync_restaurant(
        db_session,
        restaurant_id=restaurant.id,
        since=datetime.now(UTC) - timedelta(days=2),
        source=FakeInventorySource(),
    )

    known = (
        (
            await db_session.execute(
                select(OrderRaw.provider_order_id).where(
                    OrderRaw.restaurant_id == restaurant.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert known, "the fake should have produced at least one order"

    async def orders_now() -> int:
        return (
            await db_session.execute(
                select(func.count())
                .select_from(OrderRaw)
                .where(OrderRaw.restaurant_id == restaurant.id)
            )
        ).scalar_one()

    event = {
        "type": "order.created",
        "data": {
            "object": {
                "order_created": {
                    "order_id": known[0],
                    "location_id": "acct-webhook",
                }
            }
        },
    }

    before = await orders_now()
    first = await client.post("/webhooks/square", json=event)
    second = await client.post("/webhooks/square", json=event)

    assert first.status_code == 200, first.json()
    assert second.status_code == 200
    assert second.json()["inserted"] == 0, "a replay must insert nothing"
    assert await orders_now() == before, "a replay must not add rows"


async def test_a_body_that_is_not_json_is_refused(client):
    r = await client.post(
        "/webhooks/square",
        content=b"not json at all",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400
