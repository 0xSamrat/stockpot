"""Signing up gets you YOUR OWN kitchen.

Before this existed the website held one API key and used it for every
visitor, so every signed-in account was the same kitchen — a new user could
see the demo kitchen's stock, trades and money.

The tests that carry weight:

  1. claiming twice gives the SAME kitchen, never a second one
  2. the service path cannot reach a kitchen nobody owns (all six seeded ones)
  3. no service key configured means REFUSE, never "allow"
  4. one account's key cannot act as another account's kitchen
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import app
from app.models import Restaurant

SERVICE_KEY = "svc_test_only_not_a_real_secret"
SERVICE_HEADER = "X-Service-Key"
USER_HEADER = "X-Auth-User"


@pytest.fixture(autouse=True)
def service_key(monkeypatch):
    """Pinned, so a developer's own .env cannot decide whether these pass."""
    monkeypatch.setenv("SERVICE_KEY", SERVICE_KEY)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


def svc(user_id: uuid.UUID | str) -> dict[str, str]:
    return {SERVICE_HEADER: SERVICE_KEY, USER_HEADER: str(user_id)}


# ==========================================================================
# Claiming a kitchen
# ==========================================================================


async def test_signing_up_creates_a_kitchen(client, db_session):
    user = uuid.uuid4()
    res = await client.post(
        "/kitchens", json={"name": "Sam's Kitchen"}, headers=svc(user)
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["name"] == "Sam's Kitchen"
    assert body["created"] is True

    row = await db_session.get(Restaurant, uuid.UUID(body["restaurant_id"]))
    assert row is not None
    assert row.auth_user_id == user


async def test_claiming_twice_returns_the_same_kitchen(client):
    """THE one. A retry, a double-click, or a page refresh after signup must
    not leave someone owning two kitchens."""
    user = uuid.uuid4()
    first = await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))
    second = await client.post(
        "/kitchens", json={"name": "Something Else"}, headers=svc(user)
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["restaurant_id"] == second.json()["restaurant_id"]
    assert first.json()["created"] is True
    assert second.json()["created"] is False
    # The second call must not rename the kitchen out from under them.
    assert second.json()["name"] == "Mine"


async def test_a_new_kitchen_starts_in_shadow_mode(client, db_session):
    """A brand new kitchen watches before it spends. Onboarding step 4."""
    res = await client.post(
        "/kitchens", json={"name": "Careful"}, headers=svc(uuid.uuid4())
    )
    row = await db_session.get(Restaurant, uuid.UUID(res.json()["restaurant_id"]))
    assert row.shadow_mode is True


async def test_two_accounts_get_two_different_kitchens(client):
    a = await client.post("/kitchens", json={"name": "A"}, headers=svc(uuid.uuid4()))
    b = await client.post("/kitchens", json={"name": "B"}, headers=svc(uuid.uuid4()))
    assert a.json()["restaurant_id"] != b.json()["restaurant_id"]


# ==========================================================================
# The service path must not be a way in
# ==========================================================================


async def test_no_service_key_configured_refuses(client, monkeypatch):
    """An unset secret must mean REFUSE. A blank secret that compares equal to
    a blank header would open the whole API."""
    monkeypatch.delenv("SERVICE_KEY", raising=False)
    get_settings.cache_clear()

    res = await client.post("/kitchens", json={"name": "X"}, headers=svc(uuid.uuid4()))
    assert res.status_code == 401


async def test_a_blank_service_key_header_refuses(client):
    res = await client.post(
        "/kitchens",
        json={"name": "X"},
        headers={SERVICE_HEADER: "", USER_HEADER: str(uuid.uuid4())},
    )
    assert res.status_code == 401


async def test_a_wrong_service_key_refuses(client):
    res = await client.post(
        "/kitchens",
        json={"name": "X"},
        headers={SERVICE_HEADER: "svc_wrong", USER_HEADER: str(uuid.uuid4())},
    )
    assert res.status_code == 401


async def test_the_service_path_cannot_reach_an_unowned_kitchen(client, db_session):
    """THE dangerous one. All six seeded kitchens have auth_user_id NULL. No
    request may ever resolve to one of them through this path — that would
    hand a stranger the demo kitchen's money."""
    seeded = Restaurant(name="Seeded Demo Kitchen")
    db_session.add(seeded)
    await db_session.flush()
    assert seeded.auth_user_id is None

    res = await client.get("/onboarding/state", headers=svc(uuid.uuid4()))
    assert res.status_code == 401


async def test_a_user_with_no_kitchen_yet_is_refused_not_given_one(client):
    """GET must not quietly create. Only POST /kitchens creates."""
    res = await client.get("/onboarding/state", headers=svc(uuid.uuid4()))
    assert res.status_code == 401


# ==========================================================================
# Once claimed, the service path acts as that kitchen and no other
# ==========================================================================


async def test_the_service_path_acts_as_that_users_kitchen(client):
    user = uuid.uuid4()
    made = await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))

    res = await client.get("/onboarding/state", headers=svc(user))
    assert res.status_code == 200
    assert res.json()["restaurant"] == "Mine"
    assert made.json()["name"] == "Mine"


async def test_one_account_cannot_act_as_anothers_kitchen(client):
    alice, bob = uuid.uuid4(), uuid.uuid4()
    await client.post("/kitchens", json={"name": "Alice's"}, headers=svc(alice))
    await client.post("/kitchens", json={"name": "Bob's"}, headers=svc(bob))

    res = await client.get("/onboarding/state", headers=svc(bob))
    assert res.json()["restaurant"] == "Bob's"


async def test_the_api_key_path_still_works(client, db_session):
    """The five demo kitchens, `make check` and curl all use this. It must not
    have changed."""
    from app.security.apikeys import issue_api_key

    r = Restaurant(name="Key Kitchen")
    db_session.add(r)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=r.id)
    await db_session.flush()

    res = await client.get("/onboarding/state", headers={"X-API-Key": key})
    assert res.status_code == 200
    assert res.json()["restaurant"] == "Key Kitchen"


async def test_a_service_key_does_not_let_you_skip_the_user_header(client):
    res = await client.get("/onboarding/state", headers={SERVICE_HEADER: SERVICE_KEY})
    assert res.status_code == 401


async def test_a_rubbish_user_id_is_refused_not_crashed(client):
    res = await client.get(
        "/onboarding/state",
        headers={SERVICE_HEADER: SERVICE_KEY, USER_HEADER: "not-a-uuid"},
    )
    assert res.status_code == 401
