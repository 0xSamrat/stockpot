"""Authorising a card during setup, before any trade exists.

⚠️ THE CLAIM THIS WHOLE DESIGN RESTS ON: a mandate created during onboarding
is found by the charge path later, with no schema change and no change to how
charges work. `test_the_charge_path_finds_a_mandate_set_up_during_onboarding`
is that claim. If it ever fails, the feature is decoration.

⚠️ AND THE ONE IT MUST NOT BREAK: `GET /onboarding/state` runs on every page
load and gates every protected page. It must never call Prava.

Context for the wording on screen — `docs/05-RISKS.md`, 31 Jul: the mandate
lasts 7 days but the AUTHORIZATION inside it goes stale in about two hours.
Setting one up early is a head start, never a guarantee.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.clients.prava.fake import FakePravaClient
from app.config import get_settings
from app.main import app
from app.models import Restaurant
from app.settlement import open_standing_authorisation

SERVICE_KEY = "svc_test_only_not_a_real_secret"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """⚠️ PINNED, AND PRAVA IS PINNED **OFF**.

    Without this the developer's own `.env` supplies `PRAVA_SECRET_KEY` and
    these tests hit the REAL payment sandbox — which is exactly what happened
    the first time this file was run, and the failure that revealed it was a
    live "Invalid request body" coming back over the network.

    A test suite that talks to a payment provider is not a test suite.
    """
    monkeypatch.setenv("SERVICE_KEY", SERVICE_KEY)
    # Set EMPTY, not deleted. pydantic-settings still reads the `.env` FILE,
    # so removing the OS variable leaves the developer's real key in play —
    # an environment variable overrides the file, a missing one does not.
    monkeypatch.setenv("PRAVA_SECRET_KEY", "")
    monkeypatch.setenv("PRAVA_BASE_URL", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def svc(user_id) -> dict[str, str]:
    return {"X-Service-Key": SERVICE_KEY, "X-Auth-User": str(user_id)}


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


@pytest.fixture
async def kitchen(db_session):
    r = Restaurant(name="Mandate Kitchen", auto_threshold_minor=250_000)
    db_session.add(r)
    await db_session.flush()
    return r


# ==========================================================================
# THE claim
# ==========================================================================


async def test_the_charge_path_finds_a_mandate_set_up_during_onboarding(kitchen):
    """The entire mechanism. Onboarding creates the mandate under the SAME
    user id the charge path builds — `stockpot-{restaurant_id}` — so
    `find_mandate_for_user` picks it up when a trade is won, with nothing
    stored on our side and no change to how charges work."""
    prava = FakePravaClient()

    await open_standing_authorisation(
        prava, restaurant=kitchen, cap_minor=250_000, currency="INR"
    )

    # Exactly what app/api/fulfilment.py builds when a trade needs paying.
    found = await prava.find_mandate_for_user(f"stockpot-{kitchen.id}")
    assert found is not None, "the charge path would not see this mandate"
    assert found.is_chargeable
    assert found.approved_amount_minor == 250_000


async def test_it_writes_no_mandate_row(kitchen, db_session):
    """Mandates are per-listing by design — UNIQUE(listing_id), NOT NULL.
    Prava holds the standing one; duplicating it on the money path would mean
    loosening that constraint for no gain."""
    from sqlalchemy import func, select

    from app.models import Mandate

    before = (
        await db_session.execute(select(func.count()).select_from(Mandate))
    ).scalar_one()
    await open_standing_authorisation(
        FakePravaClient(), restaurant=kitchen, cap_minor=100_000, currency="INR"
    )
    after = (
        await db_session.execute(select(func.count()).select_from(Mandate))
    ).scalar_one()
    assert before == after


async def test_one_kitchen_never_gets_anothers_mandate(db_session):
    a = Restaurant(name="Alice's")
    b = Restaurant(name="Bob's")
    db_session.add_all([a, b])
    await db_session.flush()

    prava = FakePravaClient()
    await open_standing_authorisation(
        prava, restaurant=a, cap_minor=100_000, currency="INR"
    )

    assert await prava.find_mandate_for_user(f"stockpot-{a.id}") is not None
    assert await prava.find_mandate_for_user(f"stockpot-{b.id}") is None


async def test_the_approve_url_is_returned_for_the_passkey(kitchen):
    """Nothing is authorised until a human uses their passkey. The URL is the
    whole point of the call."""
    url = await open_standing_authorisation(
        FakePravaClient(), restaurant=kitchen, cap_minor=100_000, currency="INR"
    )
    assert url.startswith("https://")


# ==========================================================================
# The endpoints
# ==========================================================================


@pytest.fixture
async def signed_up(client):
    user = uuid.uuid4()
    res = await client.post(
        "/kitchens", json={"name": "Card Kitchen"}, headers=svc(user)
    )
    return {"user": user, "headers": svc(user), "body": res.json()}


async def test_without_an_email_it_says_which_field_is_missing(signed_up, client):
    """FOUND LIVE, 2 Aug. Prava rejects an empty user_email with a flat
    "Invalid request body", which reached the owner as a 502 telling them
    nothing. Name the missing field instead of passing the provider through."""
    res = await client.post(
        "/onboarding/mandate", json={}, headers=signed_up["headers"]
    )
    assert res.status_code == 422
    assert "email" in res.json()["detail"].lower()


async def set_email(client, headers):
    await client.post(
        "/onboarding/payment-email",
        json={"email": "chef@example.com"},
        headers=headers,
    )


async def test_setting_up_a_card_returns_somewhere_to_approve_it(signed_up, client):
    await set_email(client, signed_up["headers"])
    res = await client.post(
        "/onboarding/mandate", json={}, headers=signed_up["headers"]
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["approve_url"].startswith("https://")
    # Defaults to the kitchen's own spending limit, not an invented number.
    assert body["cap_minor"] == 100_000


async def test_the_cap_can_be_chosen(signed_up, client):
    await set_email(client, signed_up["headers"])
    res = await client.post(
        "/onboarding/mandate",
        json={"cap_minor": 500_000},
        headers=signed_up["headers"],
    )
    assert res.json()["cap_minor"] == 500_000


async def test_a_negative_cap_is_refused(signed_up, client):
    res = await client.post(
        "/onboarding/mandate", json={"cap_minor": -1}, headers=signed_up["headers"]
    )
    assert res.status_code == 422


async def test_before_authorising_the_status_says_so(signed_up, client):
    res = await client.get("/onboarding/mandate", headers=signed_up["headers"])
    assert res.status_code == 200
    assert res.json()["authorised"] is False


async def test_setting_up_a_card_needs_a_signed_in_kitchen(client):
    assert (await client.post("/onboarding/mandate", json={})).status_code == 401
    assert (await client.get("/onboarding/mandate")).status_code == 401


# ==========================================================================
# What it must not break
# ==========================================================================


async def test_the_state_endpoint_never_calls_prava(signed_up, client, monkeypatch):
    """`/onboarding/state` gates every protected page. Putting a third-party
    call in it would put Prava in the path of the whole website."""

    def explode(*_a, **_k):
        raise AssertionError("/onboarding/state must not talk to Prava")

    monkeypatch.setattr("app.api.onboarding.prava_client_for", explode, raising=False)

    res = await client.get("/onboarding/state", headers=signed_up["headers"])
    assert res.status_code == 200


async def test_going_live_never_requires_a_card(signed_up, client, db_session):
    """THE trap in moving the card onto the go-live screen.

    Two reasons it must stay optional, and both are real:

      1. the authorisation dies in about two hours, so requiring it would
         lock a kitchen out of its own app by tea time
      2. a kitchen that only SELLS never needs a card at all — the money
         comes to them

    Going live needs a counted shelf. It must never need a card.
    """
    from app.models import Item, StockSnapshot

    rid = uuid.UUID(signed_up["body"]["restaurant_id"])
    item = Item(restaurant_id=rid, sku="paneer", name="Paneer", unit="kg")
    db_session.add(item)
    await db_session.flush()
    db_session.add(
        StockSnapshot(restaurant_id=rid, item_id=item.id, qty=10, source="counted")
    )
    await db_session.flush()

    # No card, no payment email — and it still goes live.
    res = await client.post(
        "/onboarding/shadow-mode",
        json={"watching": False},
        headers=signed_up["headers"],
    )
    assert res.status_code == 200, res.text

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    assert state["shadow_mode"] is False
    card = next(s for s in state["steps"] if s["step"] == 8)
    assert card["done"] is False, "went live with no card, exactly as intended"


async def test_the_card_step_is_never_a_gate(signed_up, client):
    """An authorisation that reliably lapses must never block setup."""
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step = next(s for s in state["steps"] if s["step"] == 8)
    assert step["gate"] is False
    assert state["blocked"] == ["Connect your sales"]
