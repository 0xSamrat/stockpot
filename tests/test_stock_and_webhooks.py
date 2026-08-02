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


# ==========================================================================
# The counting screen has to list things to count
# ==========================================================================


class TestItListsIngredientsNotJustCountedOnes:
    """⚠️ THE BUG SAMRAT FOUND ON 2 AUG.

    Connect a real Square till and the waste screen said "₹468.09 went in the
    bin over the last 2 days" — while the very next step said "nothing to
    count yet, no sales have come through your till yet". Both cannot be true.

    GET /stock returned only ingredients with a `stock_snapshots` row, and
    Square NEVER supplies ingredient stock — that is the whole reason
    POST /stock/count exists. So a real signup got an empty list and a message
    blaming missing sales they had actually made.

    Sample sales hid it completely: the fake POS DOES supply stock, so only
    people connecting a real till ever saw it.
    """

    async def test_an_uncounted_ingredient_still_gets_a_row(self, client, kitchen):
        """The fixture kitchen cooks with three things and has counted none."""
        stock = (await client.get("/stock", headers=kitchen["headers"])).json()["stock"]
        assert {s["sku"] for s in stock} == {"paneer", "chicken", "cream"}
        assert all(s["counted"] is False for s in stock)
        assert all(s["qty"] == "0" for s in stock)

    async def test_it_carries_the_real_name_and_unit(self, client, kitchen):
        stock = (await client.get("/stock", headers=kitchen["headers"])).json()["stock"]
        cream = next(s for s in stock if s["sku"] == "cream")
        assert cream["name"] == "Cream"
        assert cream["unit"] == "l", "the unit must survive from the item"

    async def test_counting_one_does_not_hide_the_others(self, client, kitchen):
        await client.post(
            "/stock/count",
            headers=kitchen["headers"],
            json={"counts": [{"sku": "paneer", "qty": "9"}]},
        )
        stock = (await client.get("/stock", headers=kitchen["headers"])).json()["stock"]
        by_sku = {s["sku"]: s for s in stock}
        assert len(by_sku) == 3, "the two uncounted ingredients vanished"
        assert by_sku["paneer"]["counted"] is True
        assert by_sku["paneer"]["qty"] == "9.000"
        assert by_sku["chicken"]["counted"] is False

    async def test_a_kitchen_with_no_ingredients_really_is_empty(
        self, client, db_session
    ):
        """The empty state must still exist — it just has to be TRUE. A kitchen
        that has genuinely sold nothing has nothing to count."""
        from app.security.apikeys import issue_api_key

        blank = Restaurant(name="Never Sold Anything")
        db_session.add(blank)
        await db_session.flush()
        key = await issue_api_key(db_session, restaurant_id=blank.id)
        await db_session.flush()

        stock = (await client.get("/stock", headers={"X-API-Key": key})).json()["stock"]
        assert stock == []

    async def test_the_brain_still_sees_only_real_stock(self, db_session, kitchen):
        """⚠️ Padding a counting screen is helpful. Padding what the BRAIN sees
        would invent stock that is not there and let an agent sell it."""
        from app.brain import store as brain_store

        positions = await brain_store.current_stock(
            db_session, kitchen["restaurant"].id
        )
        assert positions == [], "the brain must not see uncounted ingredients"


# ==========================================================================
# Suggested counts — so nobody has to type seven numbers to try the app
# ==========================================================================


class TestSuggestedCounts:
    """⚠️ IT SUGGESTS, IT DOES NOT SAVE.

    Writing straight to `stock_snapshots` would tick "count what is on your
    shelf" for a shelf nobody looked at, and hand the agent stock it trusts
    off the back of a button nobody read.
    """

    async def test_it_suggests_something_for_every_ingredient(self, client, kitchen):
        body = (await client.get("/stock/suggested", headers=kitchen["headers"])).json()
        assert {c["sku"] for c in body["counts"]} == {"paneer", "chicken", "cream"}
        assert all(float(c["qty"]) > 0 for c in body["counts"])

    async def test_it_writes_nothing(self, client, kitchen, db_session):
        """The whole point. Ask twice, and the shelf is still uncounted."""
        from app.brain import store as brain_store

        await client.get("/stock/suggested", headers=kitchen["headers"])
        await client.get("/stock/suggested", headers=kitchen["headers"])

        assert (
            await brain_store.current_stock(db_session, kitchen["restaurant"].id)
        ) == [], "suggesting must never put stock on the shelf"

    async def test_the_same_kitchen_gets_the_same_suggestion(self, client, kitchen):
        """Deterministic, never random, so a restart does not change it."""
        first = (
            await client.get("/stock/suggested", headers=kitchen["headers"])
        ).json()["counts"]
        second = (
            await client.get("/stock/suggested", headers=kitchen["headers"])
        ).json()["counts"]
        assert first == second

    async def test_two_kitchens_get_different_suggestions(self, client, db_session):
        """⚠️ IDENTICAL FRIDGES MEAN A SILENT MARKET. If every kitchen holds
        the same cover of everything, no signal ever fires and there is
        nothing to trade.

        ⚠️ THE IDS ARE FIXED, AND THEY HAVE TO BE. This first ran with
        database-generated ids and failed about one run in twenty-seven: three
        ingredients, three buckets, so two random kitchens land on the same
        shape now and then. A test that fails at random teaches you to ignore
        it. Pinning the ids makes the hash deterministic — if the bucket rule
        ever changes these two may need reselecting, which is a fair price for
        never seeing a phantom failure.
        """
        import uuid as _uuid

        from app.security.apikeys import issue_api_key

        fixed = [
            _uuid.UUID("11111111-1111-4111-8111-111111111111"),
            _uuid.UUID("22222222-2222-4222-8222-222222222222"),
        ]

        shapes = []
        for rid, name in zip(fixed, ("Kitchen One", "Kitchen Two"), strict=True):
            r = Restaurant(id=rid, name=name)
            db_session.add(r)
            await db_session.flush()
            for sku, unit in (("paneer", "kg"), ("chicken", "kg"), ("cream", "l")):
                db_session.add(
                    Item(restaurant_id=r.id, sku=sku, name=sku.title(), unit=unit)
                )
            key = await issue_api_key(db_session, restaurant_id=r.id)
            await db_session.flush()
            body = (
                await client.get("/stock/suggested", headers={"X-API-Key": key})
            ).json()
            shapes.append([c["days_of_cover"] for c in body["counts"]])

        assert shapes[0] != shapes[1], "two kitchens were given identical fridges"

    async def test_it_says_the_numbers_are_made_up(self, client, kitchen):
        body = (await client.get("/stock/suggested", headers=kitchen["headers"])).json()
        assert "Made-up" in body["detail"]

    async def test_a_kitchen_with_no_ingredients_gets_nothing(self, client, db_session):
        from app.security.apikeys import issue_api_key

        blank = Restaurant(name="Sold Nothing Ever")
        db_session.add(blank)
        await db_session.flush()
        key = await issue_api_key(db_session, restaurant_id=blank.id)
        await db_session.flush()

        body = (await client.get("/stock/suggested", headers={"X-API-Key": key})).json()
        assert body["counts"] == []
        assert "until some sales" in body["detail"]

    async def test_signed_out_is_refused(self, client):
        assert (await client.get("/stock/suggested")).status_code == 401
