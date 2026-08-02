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
from sqlalchemy import select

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


# ==========================================================================
# Step 1 — the gate a new kitchen has to pass
# ==========================================================================


@pytest.fixture
async def signed_up(client):
    """A freshly claimed kitchen, exactly as the website leaves one."""
    user = uuid.uuid4()
    res = await client.post(
        "/kitchens", json={"name": "New Kitchen"}, headers=svc(user)
    )
    return {"user": user, "headers": svc(user), "body": res.json()}


async def test_a_new_kitchen_has_not_passed_the_gate(signed_up, client):
    """It must start blocked, or the gate means nothing."""
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_one = next(s for s in state["steps"] if s["step"] == 1)
    assert step_one["gate"] is True
    assert step_one["done"] is False


# ==========================================================================
# A tick means YOU DID IT
# ==========================================================================


async def test_nothing_is_ticked_that_the_owner_did_not_do(signed_up, client):
    """FOUND ON SCREEN. A brand new kitchen showed green ticks against
    "agent watching" and "set a spending limit ₹1,000" — neither of which the
    owner had touched. They ticked because a DEFAULT existed, which is the
    screen telling a small lie about what has happened."""
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    done = [s["name"] for s in state["steps"] if s["kind"] == "task" and s["done"]]
    assert done == [], f"a new kitchen has done nothing, but these ticked: {done}"


async def test_every_step_says_whether_it_is_a_task_or_a_fact(signed_up, client):
    """ "5 kitchens trading right now" is true, but it is not YOUR to-do. It is
    stated, never ticked."""
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    for s in state["steps"]:
        assert s["kind"] in {"task", "fact"}, s


async def test_the_detail_line_is_english_not_an_endpoint(signed_up, client):
    """`POST /stock/count` was on screen as an instruction to the owner."""
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    for s in state["steps"]:
        detail = s["detail"] or ""
        assert not detail.startswith(("GET ", "POST ", "PATCH ", "/")), (
            f"step {s['step']} shows an API endpoint to the owner: {detail!r}"
        )


async def test_trading_for_real_is_done_only_once_you_switch_it_on(
    signed_up, client, db_session
):
    """Step 4 was hardcoded True. It is the graduation, so it must be false
    until the owner actually turns shadow mode off."""
    from app.models import Restaurant

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_four = next(s for s in state["steps"] if s["step"] == 4)
    assert step_four["done"] is False

    rid = uuid.UUID(signed_up["body"]["restaurant_id"])
    kitchen = await db_session.get(Restaurant, rid)
    kitchen.shadow_mode = False
    await db_session.flush()

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_four = next(s for s in state["steps"] if s["step"] == 4)
    assert step_four["done"] is True


# ==========================================================================
# Setting a spending limit — step 6 had no way to be set at all
# ==========================================================================


async def test_the_spending_limit_can_be_set(signed_up, client, db_session):
    res = await client.post(
        "/onboarding/spending-limit",
        json={"amount_minor": 250_000},
        headers=signed_up["headers"],
    )
    assert res.status_code == 200, res.text

    from app.models import Restaurant

    rid = uuid.UUID(signed_up["body"]["restaurant_id"])
    await db_session.refresh(await db_session.get(Restaurant, rid))
    kitchen = await db_session.get(Restaurant, rid)
    assert kitchen.auto_threshold_minor == 250_000


async def test_a_negative_spending_limit_is_refused(signed_up, client):
    res = await client.post(
        "/onboarding/spending-limit",
        json={"amount_minor": -1},
        headers=signed_up["headers"],
    )
    assert res.status_code == 422


async def test_the_spending_limit_needs_a_signed_in_kitchen(client):
    res = await client.post("/onboarding/spending-limit", json={"amount_minor": 100})
    assert res.status_code == 401


async def test_sample_data_passes_the_gate(signed_up, client):
    res = await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    assert res.status_code == 200, res.text
    assert res.json()["connected"] is True

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_one = next(s for s in state["steps"] if s["step"] == 1)
    assert step_one["done"] is True


async def test_sample_data_gives_the_kitchen_something_to_work_with(signed_up, client):
    """Without history the waste number is blank and the agent has nothing to
    reason about — the signup path would dead-end on an empty screen."""
    await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    waste = (await client.get("/onboarding/waste", headers=signed_up["headers"])).json()

    assert waste["ready"] is True
    assert waste["basis"] == "estimate", "it must never claim to be measured"
    assert waste["days_with_data"] > 0


async def test_starter_history_is_labelled_as_generated(signed_up, client, db_session):
    """It must never be counted as real Square sales."""
    from sqlalchemy import select

    from app.models import OrderRaw

    await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    rid = uuid.UUID(signed_up["body"]["restaurant_id"])
    rows = (
        (
            await db_session.execute(
                select(OrderRaw).where(OrderRaw.restaurant_id == rid)
            )
        )
        .scalars()
        .all()
    )
    assert rows
    assert all(r.payload_jsonb["raw"]["source"] == "generated" for r in rows), (
        "starter sales must never be counted as real Square trading"
    )


async def test_clicking_sample_twice_does_not_double_the_history(signed_up, client):
    """Idempotent by inspection — a second click must not write 45 more days."""
    first = await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    second = await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    assert first.json()["starter_history"]["created"] is True
    assert second.json()["starter_history"]["created"] is False


async def test_sample_data_does_not_tick_the_stock_count_for_you(signed_up, client):
    """FOUND WALKING THE FLOW. Sample sales write stock as well as orders, so
    'count what is on your shelf' ticked for a shelf nobody had looked at —
    and the guided setup then skipped that screen entirely."""
    await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_five = next(s for s in state["steps"] if s["step"] == 5)
    assert step_five["done"] is False, "nobody counted this shelf"


async def test_counting_the_shelf_yourself_does_tick_it(signed_up, client):
    await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    res = await client.post(
        "/stock/count",
        json={"counts": [{"sku": "paneer", "qty": 40}]},
        headers=signed_up["headers"],
    )
    assert res.status_code == 200, res.text

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step_five = next(s for s in state["steps"] if s["step"] == 5)
    assert step_five["done"] is True


async def test_going_live_needs_a_shelf_someone_actually_counted(signed_up, client):
    """Sample stock is a guess by definition, and this guard exists to stop
    real money going out against a guess."""
    await client.post(
        "/onboarding/pos", json={"provider": "sample"}, headers=signed_up["headers"]
    )
    refused = await client.post(
        "/onboarding/shadow-mode",
        json={"watching": False},
        headers=signed_up["headers"],
    )
    assert refused.status_code == 409

    await client.post(
        "/stock/count",
        json={"counts": [{"sku": "paneer", "qty": 40}]},
        headers=signed_up["headers"],
    )
    allowed = await client.post(
        "/onboarding/shadow-mode",
        json={"watching": False},
        headers=signed_up["headers"],
    )
    assert allowed.status_code == 200


# ==========================================================================
# Step 8 — where the payment request goes
# ==========================================================================


async def test_a_new_kitchen_has_nowhere_to_send_a_payment_request(signed_up, client):
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step = next(s for s in state["steps"] if s["step"] == 8)
    assert step["kind"] == "task", "it is something the owner does"
    assert step["done"] is False


async def test_setting_the_payment_email_ticks_it(signed_up, client, db_session):
    res = await client.post(
        "/onboarding/payment-email",
        json={"email": "chef@example.com"},
        headers=signed_up["headers"],
    )
    assert res.status_code == 200, res.text

    from app.models import Restaurant

    rid = uuid.UUID(signed_up["body"]["restaurant_id"])
    kitchen = await db_session.get(Restaurant, rid)
    assert kitchen.owner_email == "chef@example.com"

    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    step = next(s for s in state["steps"] if s["step"] == 8)
    assert step["done"] is True


async def test_a_rubbish_payment_email_is_refused(signed_up, client):
    res = await client.post(
        "/onboarding/payment-email",
        json={"email": "not-an-email"},
        headers=signed_up["headers"],
    )
    assert res.status_code == 422


async def test_the_payment_email_belongs_to_the_kitchen_not_the_settings(
    signed_up, client, db_session
):
    """THE reason this column exists. There was one OWNER_EMAIL shared by
    every kitchen, so once real people signed up every payment request would
    have gone to the same person."""
    from app.models import Restaurant

    alice = signed_up
    bob_user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Bob's"}, headers=svc(bob_user))

    await client.post(
        "/onboarding/payment-email",
        json={"email": "alice@example.com"},
        headers=alice["headers"],
    )
    await client.post(
        "/onboarding/payment-email",
        json={"email": "bob@example.com"},
        headers=svc(bob_user),
    )

    a = await db_session.get(Restaurant, uuid.UUID(alice["body"]["restaurant_id"]))
    b = (
        (
            await db_session.execute(
                select(Restaurant).where(Restaurant.auth_user_id == bob_user)
            )
        )
        .scalars()
        .first()
    )
    assert a.owner_email == "alice@example.com"
    assert b.owner_email == "bob@example.com"


async def test_a_broken_square_does_not_cost_you_the_connection(
    signed_up, client, monkeypatch
):
    """Connecting used to save the token and pull nothing, so a real till gave
    you an empty kitchen. It pulls now — but a slow or broken Square must not
    throw away the token you just pasted."""

    async def boom(*_a, **_k):
        raise RuntimeError("square is down")

    monkeypatch.setattr("app.api.onboarding.sync_restaurant", boom)

    res = await client.post(
        "/onboarding/pos",
        json={"provider": "square", "access_token": "tok", "account_id": "acc"},
        headers=signed_up["headers"],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["connected"] is True, "the token must survive a failed pull"
    assert body["pulled"] is None, "and it must not claim data arrived"

    # The gate is passed on the CONNECTION, so setup can carry on.
    state = (await client.get("/onboarding/state", headers=signed_up["headers"])).json()
    assert next(s for s in state["steps"] if s["step"] == 1)["done"] is True


async def test_connecting_square_without_a_token_is_refused(signed_up, client):
    res = await client.post(
        "/onboarding/pos", json={"provider": "square"}, headers=signed_up["headers"]
    )
    assert res.status_code == 422


async def test_an_unknown_provider_is_refused(signed_up, client):
    res = await client.post(
        "/onboarding/pos", json={"provider": "sqaure"}, headers=signed_up["headers"]
    )
    assert res.status_code == 422


async def test_the_gate_cannot_be_passed_without_signing_in(client):
    res = await client.post("/onboarding/pos", json={"provider": "sample"})
    assert res.status_code == 401


# ==========================================================================
# Renaming — a kitchen should not be stuck with a mangled email address
# ==========================================================================


async def test_an_owner_can_rename_their_kitchen(client, db_session):
    """A kitchen is first named from the email address, so signing up as
    bombaycanteen@gmail.com gives "bombaycanteen's Kitchen". That name is shown
    to every other kitchen and to strangers in judge mode."""
    user = uuid.uuid4()
    await client.post(
        "/kitchens", json={"name": "bombaycanteen's Kitchen"}, headers=svc(user)
    )

    res = await client.post(
        "/kitchens/rename", json={"name": "The Bombay Canteen"}, headers=svc(user)
    )
    assert res.status_code == 200, res.text
    assert res.json()["name"] == "The Bombay Canteen"
    assert "now called The Bombay Canteen" in res.json()["detail"]

    state = await client.get("/onboarding/state", headers=svc(user))
    assert state.json()["restaurant"] == "The Bombay Canteen"


async def test_renaming_does_not_make_a_second_kitchen(client, db_session):
    user = uuid.uuid4()
    made = await client.post("/kitchens", json={"name": "First"}, headers=svc(user))
    await client.post("/kitchens/rename", json={"name": "Second"}, headers=svc(user))

    rows = (
        (
            await db_session.execute(
                select(Restaurant).where(Restaurant.auth_user_id == user)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert str(rows[0].id) == made.json()["restaurant_id"]
    assert rows[0].name == "Second"


async def test_claiming_again_never_undoes_a_rename(client):
    """⚠️ THE REGRESSION THIS GUARDS. The website calls POST /kitchens on every
    page load with a name built from the email. If that call could write the
    name, a rename would be silently reverted by the next page view."""
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "sam's Kitchen"}, headers=svc(user))
    await client.post(
        "/kitchens/rename", json={"name": "The Bombay Canteen"}, headers=svc(user)
    )

    again = await client.post(
        "/kitchens", json={"name": "sam's Kitchen"}, headers=svc(user)
    )
    assert again.json()["name"] == "The Bombay Canteen", "a page load renamed it back"


async def test_a_blank_name_is_refused(client):
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))
    res = await client.post("/kitchens/rename", json={"name": "   "}, headers=svc(user))
    assert res.status_code == 422


async def test_a_stranger_cannot_rename_someone_elses_kitchen(client):
    alice, bob = uuid.uuid4(), uuid.uuid4()
    await client.post("/kitchens", json={"name": "Alice's"}, headers=svc(alice))
    await client.post("/kitchens", json={"name": "Bob's"}, headers=svc(bob))

    await client.post("/kitchens/rename", json={"name": "MINE NOW"}, headers=svc(bob))

    alices = await client.get("/onboarding/state", headers=svc(alice))
    assert alices.json()["restaurant"] == "Alice's", "Bob renamed Alice's kitchen"


async def test_renaming_signed_out_is_refused(client):
    res = await client.post("/kitchens/rename", json={"name": "Anything"})
    assert res.status_code == 401


# ==========================================================================
# Where a kitchen is, and how far it will travel
# ==========================================================================


async def test_a_new_kitchen_has_no_location_and_says_so(client):
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))

    res = await client.get("/kitchens/location", headers=svc(user))
    assert res.status_code == 200
    body = res.json()
    assert body["located"] is False
    assert body["lat"] is None
    assert "however far away" in body["detail"]


async def test_setting_a_location(client):
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))

    res = await client.post(
        "/kitchens/location",
        json={"lat": 12.9716, "lng": 77.5946},
        headers=svc(user),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["located"] is True
    assert body["lat"] == pytest.approx(12.9716)
    assert "cannot bid on it" in body["detail"]


async def test_half_a_coordinate_is_refused(client):
    """⚠️ Half a location would sit in the database LOOKING set while the
    distance code rejects it anyway — worse than none at all."""
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))

    res = await client.post(
        "/kitchens/location", json={"lat": 12.9716}, headers=svc(user)
    )
    assert res.status_code == 422
    assert "both" in res.json()["detail"]


async def test_the_two_radii_save_independently(client):
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))

    await client.post(
        "/kitchens/location", json={"deliver_radius_m": 1_500}, headers=svc(user)
    )
    body = (await client.get("/kitchens/location", headers=svc(user))).json()
    assert body["deliver_radius_m"] == 1_500
    assert body["accept_radius_m"] == 5_000, "the other one must not be touched"


async def test_sending_only_the_radius_keeps_the_pin(client):
    """Every field is optional so a screen can send what changed. None must
    mean "leave it alone", never "delete it"."""
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))
    await client.post(
        "/kitchens/location",
        json={"lat": 12.9716, "lng": 77.5946},
        headers=svc(user),
    )

    await client.post(
        "/kitchens/location", json={"accept_radius_m": 9_000}, headers=svc(user)
    )
    body = (await client.get("/kitchens/location", headers=svc(user))).json()
    assert body["located"] is True, "the pin was wiped by a radius-only save"
    assert body["accept_radius_m"] == 9_000


@pytest.mark.parametrize(
    "payload",
    [
        {"lat": 91, "lng": 0},
        {"lat": 0, "lng": 181},
        {"deliver_radius_m": 0},
        {"deliver_radius_m": 500_000},
    ],
)
async def test_nonsense_is_refused(client, payload):
    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": "Mine"}, headers=svc(user))
    res = await client.post("/kitchens/location", json=payload, headers=svc(user))
    assert res.status_code == 422


async def test_a_stranger_cannot_move_someone_elses_kitchen(client):
    alice, bob = uuid.uuid4(), uuid.uuid4()
    await client.post("/kitchens", json={"name": "Alice's"}, headers=svc(alice))
    await client.post("/kitchens", json={"name": "Bob's"}, headers=svc(bob))

    await client.post(
        "/kitchens/location",
        json={"lat": 12.9716, "lng": 77.5946},
        headers=svc(bob),
    )
    alices = (await client.get("/kitchens/location", headers=svc(alice))).json()
    assert alices["located"] is False, "Bob moved Alice's kitchen"


async def test_setting_a_location_signed_out_is_refused(client):
    res = await client.post("/kitchens/location", json={"lat": 1, "lng": 1})
    assert res.status_code == 401


# ==========================================================================
# Who is near enough to trade with
# ==========================================================================


async def _kitchen_at(client, db_session, name, lat=None, lng=None):
    from app.models import Restaurant

    user = uuid.uuid4()
    await client.post("/kitchens", json={"name": name}, headers=svc(user))
    if lat is not None:
        row = (
            await db_session.execute(
                select(Restaurant).where(Restaurant.auth_user_id == user)
            )
        ).scalar_one()
        row.lat, row.lng = lat, lng
        await db_session.flush()
    return user


async def test_nearby_without_your_own_location_still_names_everyone(
    client, db_session
):
    """⚠️ CHANGED DELIBERATELY. This used to assert an empty list when you had
    no location of your own. That made the market screen fall back to printing
    eight characters of a UUID instead of a kitchen name, which is the bug this
    endpoint is now also responsible for fixing. Names always; distance when it
    can be known."""
    user = await _kitchen_at(client, db_session, "Lost")
    await _kitchen_at(client, db_session, "Somewhere", 12.9716, 77.5946)

    body = (await client.get("/kitchens/nearby", headers=svc(user))).json()
    assert body["located"] is False
    names = {n["name"] for n in body["neighbours"]}
    assert "Somewhere" in names, "a name must be available even with no pin"
    assert all(n["distance_m"] is None for n in body["neighbours"])
    assert "Set your own location" in body["detail"]


async def test_nearby_reports_distance_and_range(client, db_session):
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    await _kitchen_at(client, db_session, "Across Town", 12.9352, 77.6245)
    await _kitchen_at(client, db_session, "Far Away", 12.2958, 76.6394)

    body = (await client.get("/kitchens/nearby", headers=svc(me))).json()
    assert body["located"] is True
    by_name = {n["name"]: n for n in body["neighbours"]}

    close = by_name["Across Town"]
    assert 5_000 < close["distance_m"] < 5_400
    assert close["in_range"] is False, "default radius is 5km, this is 5.2km"

    far = by_name["Far Away"]
    assert far["distance_m"] > 100_000
    assert far["in_range"] is False


async def test_nearby_is_sorted_closest_first(client, db_session):
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    await _kitchen_at(client, db_session, "Far Away", 12.2958, 76.6394)
    await _kitchen_at(client, db_session, "Across Town", 12.9352, 77.6245)

    body = (await client.get("/kitchens/nearby", headers=svc(me))).json()
    # Only the known ones — a null distance is "cannot say", not a number, and
    # sorting it against integers is what broke this test when unlocated
    # kitchens started being listed.
    distances = [
        n["distance_m"] for n in body["neighbours"] if n["distance_m"] is not None
    ]
    assert distances == sorted(distances)


async def test_nearby_never_reveals_an_address(client, db_session):
    """⚠️ THE PRIVACY PROMISE. The location screen tells an owner that other
    kitchens see a distance, not an address. This is where that is kept."""
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    await _kitchen_at(client, db_session, "Across Town", 12.9352, 77.6245)

    res = await client.get("/kitchens/nearby", headers=svc(me))
    assert "12.9352" not in res.text, "a neighbour's latitude leaked"
    assert "77.6245" not in res.text, "a neighbour's longitude leaked"
    for n in res.json()["neighbours"]:
        assert "lat" not in n and "lng" not in n


async def test_a_kitchen_with_no_location_is_listed_with_no_distance(
    client, db_session
):
    """⚠️ ALSO CHANGED. It used to be dropped entirely. It is listed now, with
    a null distance — the map skips it because there is nothing truthful to
    draw, but the market still needs its name."""
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    await _kitchen_at(client, db_session, "Nowhere")

    body = (await client.get("/kitchens/nearby", headers=svc(me))).json()
    nowhere = next(n for n in body["neighbours"] if n["name"] == "Nowhere")
    assert nowhere["distance_m"] is None, "unknown must never read as zero"
    assert nowhere["in_range"] is True, "unknown lets the trade through"


async def test_unknown_distances_sort_last(client, db_session):
    """They are not "zero away", so they must not sort to the top."""
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    await _kitchen_at(client, db_session, "Nowhere")
    await _kitchen_at(client, db_session, "Across Town", 12.9352, 77.6245)

    body = (await client.get("/kitchens/nearby", headers=svc(me))).json()
    assert body["neighbours"][-1]["name"] == "Nowhere"


async def test_you_are_not_your_own_neighbour(client, db_session):
    me = await _kitchen_at(client, db_session, "Mine", 12.9716, 77.5946)
    body = (await client.get("/kitchens/nearby", headers=svc(me))).json()
    assert "Mine" not in {n["name"] for n in body["neighbours"]}


async def test_nearby_signed_out_is_refused(client):
    assert (await client.get("/kitchens/nearby")).status_code == 401
