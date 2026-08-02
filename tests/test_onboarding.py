"""Onboarding — the waste number, shadow mode, and linking a phone.

The tests that matter most:

  1. a linking code binds to the RIGHT kitchen, and a wrong one binds to NONE
  2. shadow mode records a full decision and places NO bid
  3. the waste number never claims to be measured
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.brain.waste import estimate_waste, spoilage_rate_for
from app.main import app
from app.models import (
    Bid,
    Item,
    LinkCode,
    OwnerContact,
    ReferencePrice,
    Restaurant,
    UsageDaily,
)
from app.onboarding import linking
from app.security.apikeys import issue_api_key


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
    r = Restaurant(name="Onboarding Test Kitchen")
    db_session.add(r)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=r.id)
    await db_session.flush()
    return {"restaurant": r, "headers": {"X-API-Key": key}}


@pytest.fixture
async def with_usage(db_session, kitchen):
    """90 days of paneer usage, priced, so waste has something to chew on."""
    r = kitchen["restaurant"]
    paneer = Item(
        restaurant_id=r.id, sku="paneer", name="Paneer", unit="kg", shelf_life_days=5
    )
    # ⚠️ A sku the seed file does NOT price. `seeds/reference-prices.json` is
    # the single price authority — inserting a ReferencePrice row here would
    # be ignored, because nothing reads that table.
    exotic = Item(
        restaurant_id=r.id,
        sku="saffron",
        name="Saffron",
        unit="kg",
        shelf_life_days=365,
    )
    db_session.add_all([paneer, exotic])
    await db_session.flush()

    today = date.today()
    for n in range(1, 31):
        day = today - timedelta(days=n)
        db_session.add(
            UsageDaily(
                restaurant_id=r.id, item_id=paneer.id, day=day, qty_used=Decimal("6")
            )
        )
        db_session.add(
            UsageDaily(
                restaurant_id=r.id, item_id=exotic.id, day=day, qty_used=Decimal("10")
            )
        )
    await db_session.flush()
    return kitchen


@pytest.fixture
async def keen_buyer(db_session, seeded):
    """A buyer that genuinely WANTS the listed paneer.

    Without this the agent abstains with "we do not cook with Paneer" and
    never reaches the shadow-mode branch at all — the test would pass for
    entirely the wrong reason.
    """
    buyer = seeded["buyer"]
    item = Item(
        restaurant_id=buyer.id,
        sku="paneer",
        name="Paneer",
        unit="kg",
        shelf_life_days=5,
        reorder_lead_time_days=3,
    )
    db_session.add(item)
    await db_session.flush()

    today = date.today()
    for n in range(1, 15):
        db_session.add(
            UsageDaily(
                restaurant_id=buyer.id,
                item_id=item.id,
                day=today - timedelta(days=n),
                qty_used=Decimal("8"),
            )
        )
    db_session.add(
        ReferencePrice(
            item_sku="paneer",
            unit="kg",
            price_minor=40_000,
            currency="INR",
            source="test-keen",
            as_of=today,
        )
    )
    await db_session.flush()
    return seeded


# ==========================================================================
# Step 2 — the waste number
# ==========================================================================


async def test_the_waste_number_always_says_it_is_an_estimate(client, with_usage):
    """THE honesty test. Square supplies sales; NOTHING measures spoilage. A
    derived number presented as measured is the claim that unravels in Q&A."""
    body = (await client.get("/onboarding/waste", headers=with_usage["headers"])).json()

    assert body["basis"] == "estimate"
    assert body["how_we_got_this"]["measured"] == "what you sold"
    assert "assumed" in body["how_we_got_this"]
    assert body["how_we_got_this"]["bands"]


async def test_it_is_computed_from_the_kitchens_own_sales(client, with_usage):
    body = (await client.get("/onboarding/waste", headers=with_usage["headers"])).json()

    # 30 days x 6kg = 180kg paneer, 15% band for a 5-day shelf life... which is
    # the 4-7 day band, so 10%.
    paneer = next(i for i in body["items"] if i["sku"] == "paneer")
    assert paneer["used_qty"] == "180.000"
    assert paneer["spoilage_rate"] == "0.10"
    assert paneer["wasted_qty"] == "18.000"
    # 18kg at ₹320/kg — the price in seeds/reference-prices.json, which is the
    # only place a price comes from.
    assert paneer["wasted_minor"] == 576_000


async def test_long_life_staples_are_not_treated_like_fresh_food(client, with_usage):
    """A flat rate would claim rice spoils as fast as paneer. It does not, and
    a number built that way is worthless."""
    body = (await client.get("/onboarding/waste", headers=with_usage["headers"])).json()

    keeps = next(i for i in body["items"] if i["sku"] == "saffron")
    paneer = next(i for i in body["items"] if i["sku"] == "paneer")
    assert Decimal(keeps["spoilage_rate"]) < Decimal(paneer["spoilage_rate"])
    assert keeps["spoilage_rate"] == "0.01"


def test_the_rate_bands_track_shelf_life():
    assert spoilage_rate_for(2) == Decimal("0.15")
    assert spoilage_rate_for(5) == Decimal("0.10")
    assert spoilage_rate_for(30) == Decimal("0.05")
    assert spoilage_rate_for(365) == Decimal("0.01")
    # Unknown gets the middle band, not the worst — guessing high inflates it.
    assert spoilage_rate_for(None) == Decimal("0.10")


async def test_the_owner_can_replace_our_assumption(client, with_usage):
    """The whole reason for showing the working."""
    body = (
        await client.get(
            "/onboarding/waste?spoilage_rate=0.5", headers=with_usage["headers"]
        )
    ).json()

    paneer = next(i for i in body["items"] if i["sku"] == "paneer")
    assert paneer["spoilage_rate"] == "0.5"
    assert paneer["wasted_qty"] == "90.000"


async def test_an_unpriced_item_adds_no_money_and_is_named(client, with_usage):
    """Inventing a price to make the headline bigger is exactly the kind of
    thing that falls apart under questioning."""
    body = (await client.get("/onboarding/waste", headers=with_usage["headers"])).json()

    saffron = next(i for i in body["items"] if i["sku"] == "saffron")
    assert saffron["priced"] is False
    assert saffron["wasted_minor"] == 0
    assert saffron["wasted_qty"] != "0.000", "still counted in quantity"
    assert "saffron" in body["how_we_got_this"]["items_with_no_reference_price"]


async def test_a_brand_new_kitchen_is_told_what_to_do(client, kitchen):
    """No sales yet is not an error — it is step 1 not being done."""
    body = (await client.get("/onboarding/waste", headers=kitchen["headers"])).json()

    assert body["ready"] is False
    assert body["basis"] == "estimate"
    assert "Connect Square" in body["message"]


async def test_waste_needs_a_key(client):
    assert (await client.get("/onboarding/waste")).status_code == 401


async def test_one_kitchen_cannot_see_anothers_waste(db_session, with_usage, client):
    other = Restaurant(name="Nosy Kitchen")
    db_session.add(other)
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=other.id)
    await db_session.flush()

    body = (await client.get("/onboarding/waste", headers={"X-API-Key": key})).json()
    assert body["ready"] is False, "they have no sales of their own"


# ==========================================================================
# Step 7 — linking codes. THE SECURITY ONES.
# ==========================================================================


async def test_a_code_binds_the_phone_to_the_right_kitchen(db_session, kitchen):
    r = kitchen["restaurant"]
    code = await linking.issue(db_session, restaurant_id=r.id)

    bound = await linking.redeem(db_session, code=code, handle="+911111111111")

    assert bound == r.id


async def test_a_code_works_exactly_once(db_session, kitchen):
    """A code that works twice lets a SECOND phone attach to the same kitchen."""
    code = await linking.issue(db_session, restaurant_id=kitchen["restaurant"].id)

    first = await linking.redeem(db_session, code=code, handle="+911111111111")
    second = await linking.redeem(db_session, code=code, handle="+912222222222")

    assert first == kitchen["restaurant"].id
    assert second is None, "the second use must be refused"


async def test_an_expired_code_is_refused(db_session, kitchen):
    code = await linking.issue(db_session, restaurant_id=kitchen["restaurant"].id)

    later = datetime.now(UTC) + timedelta(seconds=linking.TTL_SECONDS + 1)
    assert (
        await linking.redeem(db_session, code=code, handle="+911111111111", now=later)
        is None
    )


async def test_an_unknown_code_binds_nothing(db_session, kitchen):
    """It must NOT fall back to a default. Guessing wrong sends one kitchen's
    delivery codes to another kitchen's phone."""
    assert (
        await linking.redeem(db_session, code="ZZZZZZ", handle="+911111111111") is None
    )


async def test_guessing_is_rate_limited(db_session, kitchen):
    """A six-character code is brute-forceable. Unlimited guesses is not a
    defence, it is an invitation."""
    real = await linking.issue(db_session, restaurant_id=kitchen["restaurant"].id)
    attacker = "+919999999999"

    for _ in range(linking.MAX_ATTEMPTS_PER_HANDLE):
        assert await linking.redeem(db_session, code="AAAAAA", handle=attacker) is None

    # Even the CORRECT code is now refused for this handle.
    assert await linking.redeem(db_session, code=real, handle=attacker) is None
    # …but an innocent phone is unaffected.
    assert (
        await linking.redeem(db_session, code=real, handle="+911111111111") is not None
    )


async def test_the_plaintext_code_is_never_stored(db_session, kitchen):
    code = await linking.issue(db_session, restaurant_id=kitchen["restaurant"].id)

    rows = (await db_session.execute(select(LinkCode))).scalars().all()
    assert rows
    for row in rows:
        assert code not in (row.code_hash or "")


async def test_issuing_again_kills_the_previous_code(db_session, kitchen):
    """Two live codes means two phones could attach, and the owner only ever
    sees the newest."""
    r = kitchen["restaurant"]
    first = await linking.issue(db_session, restaurant_id=r.id)
    second = await linking.issue(db_session, restaurant_id=r.id)

    assert await linking.redeem(db_session, code=first, handle="+911111111111") is None
    assert await linking.redeem(db_session, code=second, handle="+911111111111") == r.id


def test_codes_are_unguessable_and_unambiguous():
    codes = {linking.generate_code() for _ in range(500)}
    assert len(codes) > 490, "codes must not collide"
    for c in codes:
        assert len(c) == linking.LENGTH
        # No characters that can be misheard or mistyped into another VALID code.
        assert not (set(c) & set("ILOU01"))


def test_a_code_is_found_in_whatever_the_human_actually_typed():
    code = "A7K2MN"
    for text in (
        f"Stockpot: link my kitchen {code}",
        f"stockpot: link my kitchen {code.lower()}",
        f"  {code}  ",
        f"link my kitchen {code}.",
    ):
        assert linking.extract_code(text) == code
    assert linking.extract_code("hello there") is None
    assert linking.extract_code("") is None


async def test_the_endpoint_returns_a_prefilled_sms_link(client, kitchen):
    body = (
        await client.post("/onboarding/link-code", headers=kitchen["headers"])
    ).json()

    assert len(body["code"]) == linking.LENGTH
    assert body["sms_link"].startswith("sms:")
    assert "link%20my%20kitchen" in body["sms_link"]
    assert body["expires_in_seconds"] == linking.TTL_SECONDS


# ==========================================================================
# Step 4 — shadow mode
# ==========================================================================


async def test_shadow_mode_records_the_decision_but_places_no_bid(
    db_session, redis, keen_buyer
):
    """The record IS the product: "yesterday your agent would have sold 12kg
    of paneer for ₹2,068 instead of binning it"."""
    from app.agents.rules import RuleDeliberator
    from app.agents.runner import consider_listing
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind

    seeded = keen_buyer
    buyer = seeded["buyer"]
    buyer.shadow_mode = True
    await db_session.flush()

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
        closes_in_seconds=300,
    )

    turn = await consider_listing(
        db_session,
        redis,
        RuleDeliberator(),
        restaurant_id=buyer.id,
        listing_id=listing.id,
    )

    assert turn is not None
    assert turn.bid_id is None, "shadow mode must not place a bid"
    bids = (
        await db_session.execute(
            select(func.count()).select_from(Bid).where(Bid.listing_id == listing.id)
        )
    ).scalar_one()
    assert bids == 0

    # But the reasoning is fully recorded, and says what it would have done.
    assert "shadow_mode" in turn.decision.tags
    assert "would_have_bid" in turn.decision.tags
    assert "watching only" in turn.decision.reasoning


async def test_leaving_shadow_mode_needs_confirmed_stock(client, kitchen):
    """Trading for real on GUESSED stock spends real money on a guess."""
    r = await client.post(
        "/onboarding/shadow-mode",
        headers=kitchen["headers"],
        json={"watching": False},
    )
    assert r.status_code == 409
    detail = r.json()["detail"]
    # The wording changed from "confirm your stock — POST /stock/count" when
    # the copy stopped being written for developers. Same meaning, and now
    # also pinned: the owner must never be shown an API endpoint.
    assert "shelf" in detail.lower()
    assert "/stock/count" not in detail


async def test_a_kitchen_not_in_shadow_mode_still_bids(db_session, redis, keen_buyer):
    """The default must be unchanged — every existing kitchen keeps trading."""
    from app.agents.rules import RuleDeliberator
    from app.agents.runner import consider_listing
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind

    seeded = keen_buyer
    assert seeded["buyer"].shadow_mode is False, "default must be off"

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
        closes_in_seconds=300,
    )
    turn = await consider_listing(
        db_session,
        redis,
        RuleDeliberator(),
        restaurant_id=seeded["buyer"].id,
        listing_id=listing.id,
    )
    assert turn is not None
    assert "shadow_mode" not in turn.decision.tags
    # And it really did bid — otherwise the shadow test above proves nothing.
    assert turn.bid_id is not None, f"expected a bid: {turn.decision.reasoning}"


# ==========================================================================
# The checklist
# ==========================================================================


async def test_state_reports_progress_without_calling_anything_an_error(
    client, kitchen
):
    body = (await client.get("/onboarding/state", headers=kitchen["headers"])).json()

    steps = {s["step"]: s for s in body["steps"]}

    # ⚠️ NAMED, NOT COUNTED. This read `len(steps) == 8` and broke the moment
    # a ninth was added — telling you a number changed, not which step went
    # missing. Adding one should be free; losing one should fail loudly.
    assert {1, 2, 4, 5, 6, 7, 8, 9} <= set(steps), "a step disappeared"
    assert steps[9]["name"].startswith("Where you are"), (
        "location must stay in the walk-through — it fails OPEN, so hiding it "
        "lets any kitchen at any distance trade with you"
    )
    # Only step 1 is a gate.
    assert steps[1]["gate"] is True
    assert all(not s["gate"] for n, s in steps.items() if n != 1)
    # A kitchen that has done nothing is "blocked" on step 1 only.
    # The wording changed from "connect a POS" when the steps stopped being
    # written in developer shorthand; the meaning of this assertion has not.
    assert body["blocked"] == ["Connect your sales"]


async def test_state_shows_the_phone_once_it_is_linked(db_session, client, kitchen):
    db_session.add(
        OwnerContact(
            restaurant_id=kitchen["restaurant"].id,
            handle="+911111111111",
            verified_at=datetime.now(UTC),
        )
    )
    await db_session.flush()

    body = (await client.get("/onboarding/state", headers=kitchen["headers"])).json()
    step7 = next(s for s in body["steps"] if s["step"] == 7)
    assert step7["done"] is True
    assert step7["detail"] == "+911111111111"


async def test_estimate_waste_is_scoped_to_one_restaurant(db_session, with_usage):
    other = uuid.uuid4()
    estimate = await estimate_waste(db_session, restaurant_id=other)
    assert estimate.total_wasted_minor == 0
    assert estimate.days_with_data == 0
    assert estimate.is_estimate is True
