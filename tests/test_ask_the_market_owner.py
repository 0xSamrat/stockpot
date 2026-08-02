"""Asking the market must post the request as YOUR kitchen, when there is one.

`/judge/shortage` is judge mode: a stranger with no account types "I ran out of
paneer" and watches the agents bid. For that to work with nobody signed in, the
request is posted on behalf of Judge's Café — and that path is on the never-cut
list in docs/03-PLAN.md.

The restaurant was hard-coded, though, so a SIGNED-IN owner using the same
screen got an auction that belonged to Judge's Café. It cleared, a seller won,
and the trade never appeared on their deliveries page — because they were not
party to it. From the outside that reads as "my bid vanished".

So: post as the caller when we know who they are, and as Judge's Café only when
we genuinely do not.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import Item, Listing, Restaurant
from app.security.apikeys import issue_api_key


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


async def _kitchen(db_session, name: str, *, sku: str = "tomato", item: str = "Tomato"):
    r = Restaurant(name=name, auto_threshold_minor=100_000)
    db_session.add(r)
    await db_session.flush()
    db_session.add(
        Item(
            restaurant_id=r.id,
            sku=sku,
            name=item,
            unit="kg",
            shelf_life_days=5,
        )
    )
    await db_session.flush()
    return r


@pytest.fixture
async def judge(db_session):
    """Judge's Café must exist — the anonymous path needs it BY NAME.

    Find-or-create: the development database is the test database, and a
    seeded Judge's Café is already in it. A second one makes the endpoint's
    own lookup ambiguous.
    """
    existing = (
        (
            await db_session.execute(
                select(Restaurant).where(Restaurant.name == "Judge's Cafe")
            )
        )
        .scalars()
        .first()
    )
    if existing:
        has_tomato = (
            (
                await db_session.execute(
                    select(Item).where(
                        Item.restaurant_id == existing.id, Item.sku == "tomato"
                    )
                )
            )
            .scalars()
            .first()
        )
        if not has_tomato:
            db_session.add(
                Item(
                    restaurant_id=existing.id,
                    sku="tomato",
                    name="Tomato",
                    unit="kg",
                    shelf_life_days=5,
                )
            )
            await db_session.flush()
        return existing
    return await _kitchen(db_session, "Judge's Cafe")


async def _owner_of(db_session, listing_id: str):
    """Whose auction is it? Read from the RESPONSE's id, so pre-existing rows
    in the shared development database cannot be mistaken for this one."""
    listing = await db_session.get(Listing, uuid.UUID(listing_id))
    return listing.restaurant_id if listing else None


async def test_a_signed_in_kitchen_gets_its_own_auction(client, db_session, judge):
    """THE REGRESSION. The auction has to belong to whoever asked for it."""
    mine = await _kitchen(db_session, "My Kitchen")
    key = await issue_api_key(db_session, restaurant_id=mine.id)
    await db_session.flush()

    r = await client.post(
        "/judge/shortage",
        json={"text": "I need 10 kg of tomato"},
        headers={"X-API-Key": key},
    )

    assert r.status_code == 200, r.text
    assert await _owner_of(db_session, r.json()["listing_id"]) == mine.id, (
        "the auction was posted for somebody else — it will never appear on "
        "this kitchen's deliveries page"
    )


async def test_a_stranger_still_gets_judge_mode(client, db_session, judge):
    """⚠️ NEVER-CUT PATH. No account, no headers, and it still works."""
    r = await client.post("/judge/shortage", json={"text": "I need 10 kg of tomato"})

    assert r.status_code == 200, r.text
    assert await _owner_of(db_session, r.json()["listing_id"]) == judge.id


async def test_the_website_acting_for_an_account_posts_as_that_account(
    client, db_session, judge
):
    """The browser never holds a key — the site proves the session instead."""
    mine = await _kitchen(db_session, "Website Kitchen")
    mine.auth_user_id = uuid.uuid4()
    await db_session.flush()

    r = await client.post(
        "/judge/shortage",
        json={"text": "I need 10 kg of tomato"},
        headers={
            "X-Service-Key": get_settings().service_key or "",
            "X-Auth-User": str(mine.auth_user_id),
        },
    )

    assert r.status_code == 200, r.text
    assert await _owner_of(db_session, r.json()["listing_id"]) == mine.id


async def test_a_kitchen_that_does_not_stock_it_is_told_so(client, db_session, judge):
    """Items belong to a kitchen. Silently posting as Judge's Café instead
    would put the trade somewhere they cannot reach it — the exact bug."""
    mine = await _kitchen(db_session, "Onion Only", sku="onion", item="Onion")
    key = await issue_api_key(db_session, restaurant_id=mine.id)
    await db_session.flush()

    r = await client.post(
        "/judge/shortage",
        json={"text": "I need 10 kg of tomato"},
        headers={"X-API-Key": key},
    )

    assert r.status_code == 422
