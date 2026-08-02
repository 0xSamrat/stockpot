"""The fulfilment path over HTTP, with roles enforced.

The two tests that matter most are the role swaps. If the buyer can verify
their own code, the handover proves nothing. If the seller can inspect, they
accept their own delivery in full every time. Either one turns the whole
"money only moves when food moves" claim into theatre.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.exchange import service as exchange_service
from app.exchange.bidding import ListingKind
from app.main import app
from app.security.apikeys import issue_api_key

D = Decimal


@pytest.fixture
async def client(db_session):
    """An HTTP client wired to the SAME session the test uses, so setup done
    in the test is visible to the endpoints."""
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
    """A won SURPLUS auction: seller posted it, buyer won it."""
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

    return {
        "listing_id": str(listing.id),
        "seller": {"X-API-Key": seller_key},
        "buyer": {"X-API-Key": buyer_key},
        "qty": seeded["qty"],
    }


# ==========================================================================
# Roles — the tests that stop this being theatre
# ==========================================================================


async def test_the_buyer_cannot_verify_their_own_code(client, trade):
    """If they could, the code proves nothing. They already know it — the
    whole point is that the SELLER has to be told it face to face."""
    code = (
        await client.get(
            f"/fulfilment/{trade['listing_id']}/code", headers=trade["buyer"]
        )
    ).json()["code"]
    await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["seller"]
    )

    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/verify",
        headers=trade["buyer"],
        json={"code": code},
    )
    assert r.status_code == 403


async def test_the_seller_cannot_inspect_their_own_delivery(client, trade):
    """They would accept it in full, every time."""
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/inspect",
        headers=trade["seller"],
        json={"outcome": "accepted", "accepted_qty": "1"},
    )
    assert r.status_code == 403


async def test_the_seller_can_never_read_the_code(client, trade):
    """The one endpoint that returns plaintext is buyer-only. If a seller could
    fetch it, no handover would be needed at all."""
    r = await client.get(
        f"/fulfilment/{trade['listing_id']}/code", headers=trade["seller"]
    )
    assert r.status_code == 403
    assert "code" not in r.json()


async def test_the_buyer_cannot_declare_themselves_en_route(client, trade):
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["buyer"]
    )
    assert r.status_code == 403


async def test_a_stranger_sees_nothing(client, trade, db_session, seeded):
    from app.models import Restaurant

    outsider = Restaurant(name="Nosy Cafe")
    db_session.add(outsider)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=outsider.id)
    await db_session.flush()

    r = await client.get(
        f"/fulfilment/{trade['listing_id']}", headers={"X-API-Key": key}
    )
    assert r.status_code == 403


async def test_no_key_at_all_is_refused(client, trade):
    assert (await client.get(f"/fulfilment/{trade['listing_id']}")).status_code == 401


# ==========================================================================
# The happy path, over HTTP, end to end
# ==========================================================================


async def test_the_whole_handover_and_payment_over_http(client, trade):
    lid = trade["listing_id"]

    # buyer reads their code
    code = (await client.get(f"/fulfilment/{lid}/code", headers=trade["buyer"])).json()[
        "code"
    ]
    assert len(code) == 6

    # seller sets off
    r = await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])
    assert r.status_code == 200
    assert r.json()["window_closes_at"]

    # seller arrives and types what the buyer told them
    r = await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": code}
    )
    assert r.json()["ok"], r.json()

    # buyer says only 12 of 15kg was usable
    r = await client.post(
        f"/fulfilment/{lid}/inspect",
        headers=trade["buyer"],
        json={"outcome": "partial", "accepted_qty": "12"},
    )
    assert r.json()["outcome"] == "partial"

    # money moves — 12/15ths of the winning price
    r = await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])
    body = r.json()
    assert r.status_code == 200, body
    assert body["status"] == "succeeded"
    assert body["amount_minor"] == 112_000
    # And it must always say which client actually ran.
    assert body["payment_client"] in ("prava-live", "recorded-fixture-fake")


async def test_charging_twice_over_http_charges_once(client, trade):
    lid = trade["listing_id"]
    code = (await client.get(f"/fulfilment/{lid}/code", headers=trade["buyer"])).json()[
        "code"
    ]
    await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])
    await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": code}
    )
    await client.post(
        f"/fulfilment/{lid}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )

    first = (
        await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])
    ).json()
    second = (
        await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])
    ).json()

    assert first["amount_minor"] == second["amount_minor"]
    assert second["already_existed"] is True
    assert second["called_prava"] is False


async def test_a_rejected_delivery_pays_nothing(client, trade):
    lid = trade["listing_id"]
    code = (await client.get(f"/fulfilment/{lid}/code", headers=trade["buyer"])).json()[
        "code"
    ]
    await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])
    await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": code}
    )
    r = await client.post(
        f"/fulfilment/{lid}/inspect",
        headers=trade["buyer"],
        json={"outcome": "rejected", "accepted_qty": "0"},
    )
    assert r.json()["outcome"] == "rejected"

    r = await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])
    assert r.status_code == 409


async def test_a_wrong_code_is_refused_and_counted(client, trade):
    lid = trade["listing_id"]
    await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])

    r = await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": "WRONG1"}
    )
    body = r.json()
    assert not body["ok"]
    assert body["attempts_remaining"] == 2
    assert "not right" in body["reason"]


async def test_cannot_inspect_before_the_code_is_verified(client, trade):
    """Otherwise the buyer could confirm goods that never turned up."""
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )
    assert r.status_code == 409


async def test_state_shows_each_party_their_own_role(client, trade):
    lid = trade["listing_id"]
    seller_view = (
        await client.get(f"/fulfilment/{lid}", headers=trade["seller"])
    ).json()
    buyer_view = (await client.get(f"/fulfilment/{lid}", headers=trade["buyer"])).json()

    assert seller_view["your_role"] == "seller"
    assert buyer_view["your_role"] == "buyer"
    # Neither view leaks the code.
    assert "code" not in seller_view
    assert "code" not in buyer_view


async def test_a_paid_trade_reaches_the_settled_state(client, trade):
    """`closed -> settled` is the terminal transition app/exchange/state.py has
    always documented. Nothing performed it until 31 Jul, so every paid trade
    sat on `closed` and nothing downstream could tell paid from unpaid."""
    lid = trade["listing_id"]
    code = (await client.get(f"/fulfilment/{lid}/code", headers=trade["buyer"])).json()[
        "code"
    ]
    await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])
    await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": code}
    )
    await client.post(
        f"/fulfilment/{lid}/inspect",
        headers=trade["buyer"],
        json={"outcome": "accepted", "accepted_qty": "15"},
    )

    before = (await client.get(f"/fulfilment/{lid}", headers=trade["buyer"])).json()
    assert before["status"] == "closed"
    assert before["charge"] is None

    await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])

    after = (await client.get(f"/fulfilment/{lid}", headers=trade["buyer"])).json()
    assert after["status"] == "settled"
    assert after["charge"]["status"] == "succeeded"
    assert after["charge"]["amount_minor"] == 140_000


async def test_a_rejected_delivery_leaves_the_listing_unsettled(client, trade):
    """Nothing was paid, so nothing is settled. If this ever goes green the
    dashboard would count a refused delivery as revenue."""
    lid = trade["listing_id"]
    code = (await client.get(f"/fulfilment/{lid}/code", headers=trade["buyer"])).json()[
        "code"
    ]
    await client.post(f"/fulfilment/{lid}/enroute", headers=trade["seller"])
    await client.post(
        f"/fulfilment/{lid}/verify", headers=trade["seller"], json={"code": code}
    )
    await client.post(
        f"/fulfilment/{lid}/inspect",
        headers=trade["buyer"],
        json={"outcome": "rejected", "accepted_qty": "0"},
    )
    await client.post(f"/fulfilment/{lid}/charge", headers=trade["seller"])

    after = (await client.get(f"/fulfilment/{lid}", headers=trade["buyer"])).json()
    assert after["status"] == "closed"
    assert after["charge"] is None


# ==========================================================================
# Telling one trade from another
# ==========================================================================
#
# The picker on the deliveries screen read "9.800kg · ₹2,673.44 · SHORTAGE".
# Run two trades of similar size and there is nothing in that line to tell them
# apart — not what the food is, not who it is with. The list has to carry
# enough to name a trade in words.


async def test_the_trade_list_says_what_the_food_is(client, trade):
    r = await client.get("/fulfilment", headers=trade["seller"])

    assert r.status_code == 200
    mine = [t for t in r.json() if t["listing_id"] == trade["listing_id"]]
    assert mine, "the seller cannot see their own trade"
    assert mine[0]["item"] == "Paneer"


async def test_the_counterparty_is_whoever_is_not_you(client, trade):
    """⚠️ IT FLIPS WITH YOUR ROLE, which is exactly the kind of thing that gets
    written backwards once and never noticed — both names are present, and
    either one looks plausible in the label."""
    as_seller = (await client.get("/fulfilment", headers=trade["seller"])).json()
    as_buyer = (await client.get("/fulfilment", headers=trade["buyer"])).json()

    seller_row = next(t for t in as_seller if t["listing_id"] == trade["listing_id"])
    buyer_row = next(t for t in as_buyer if t["listing_id"] == trade["listing_id"])

    assert seller_row["your_role"] == "seller"
    assert seller_row["other_party"] == "Judge's Cafe"
    assert buyer_row["your_role"] == "buyer"
    assert buyer_row["other_party"] == "Seller Kitchen"


async def test_a_finished_trade_says_so_in_the_list(client, trade):
    """So the picker can mark the ones with nothing left to do."""
    row = next(
        t
        for t in (await client.get("/fulfilment", headers=trade["seller"])).json()
        if t["listing_id"] == trade["listing_id"]
    )
    assert row["settled"] is False


async def test_the_single_trade_also_names_the_food(client, trade):
    r = await client.get(f"/fulfilment/{trade['listing_id']}", headers=trade["buyer"])

    assert r.status_code == 200
    assert r.json()["item"] == "Paneer"


# ==========================================================================
# Demo mode — one person, both kitchens
# ==========================================================================
#
# ⚠️ A REAL RELAXATION, WRITTEN DOWN RATHER THAN HIDDEN.
#
# A handover needs two parties and a demo has one person at one screen. On a
# laptop that was solved by holding both seeded cafés' keys; on a public
# deployment it cannot be, because the key file is gitignored and publishing
# six kitchens' keys would be the worse trade.
#
# So with DEMO_MODE on, either party to a trade may take either side of it.
# With it off — how production ships — the tests above still hold, and they
# run with it off because conftest pins it that way.


@pytest.fixture
def demo_mode(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_mode", True)


async def test_in_demo_mode_the_buyer_may_drive_the_seller_s_side(
    client, trade, demo_mode
):
    """What Samrat asked for: one person completes the whole handover."""
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["buyer"]
    )

    assert r.status_code == 200, r.text


async def test_in_demo_mode_the_seller_may_still_not_touch_a_stranger_s_trade(
    client, db_session, trade, demo_mode
):
    """⚠️ THE CHECK THAT NEVER RELAXES. Being in a demo lets you play both
    sides of YOUR trade. It does not let you into somebody else's — that is
    the one protecting another kitchen's food and another kitchen's money."""
    from app.models import Restaurant

    outsider = Restaurant(name="Nosy Kitchen", auto_threshold_minor=100_000)
    db_session.add(outsider)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=outsider.id)
    await db_session.flush()

    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers={"X-API-Key": key}
    )

    assert r.status_code == 403


async def test_with_demo_mode_off_the_roles_are_strict_again(client, trade):
    """The shipped behaviour. conftest pins DEMO_MODE off, so this is the
    default every other test in this file runs under."""
    r = await client.post(
        f"/fulfilment/{trade['listing_id']}/enroute", headers=trade["buyer"]
    )

    assert r.status_code == 403
